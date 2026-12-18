# -*- coding: utf-8 -*-
"""生成式重绘 worker。

由独立重绘环境执行，**不 import 项目内任何模块**
（两个环境的依赖不同，项目环境有 mediapipe，这里只有 torch/diffusers）。

职责单一：读 job.json → 跑 SD1.5 + ControlNet-inpaint → 把生成结果按 mask 贴回原图 → 写 out.png。

mask 语义：白色 = 要重绘的区域（头发/衣服），黑色 = 原样保留。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np
from PIL import Image, ImageFilter

MODELS = os.environ.get("GEN_MODELS") or os.path.join(os.path.dirname(__file__), "..", "data", "redraw", "models")
INPAINT_DIR = os.path.join(MODELS, "inpaint")
IP_DIR = os.path.join(MODELS, "ipadapter")

NEGATIVE = (
    "lowres, blurry, deformed, extra limbs, bad anatomy, watermark, text, "
    "cartoon, anime, painting, oversaturated, plastic skin"
)


def snap(value: int, lo: int = 384, hi: int = 896, step: int = 64) -> int:
    """把生成尺寸夹到 [lo, hi] 并对齐到 step 的倍数（SD 要求 8 的倍数，64 更稳）。"""
    v = max(lo, min(hi, int(value)))
    return int(round(v / step) * step)


def build_pipe(use_ip: bool):
    import torch
    from diffusers import StableDiffusionInpaintPipeline, UniPCMultistepScheduler

    use_cuda = torch.cuda.is_available()
    if use_cuda:
        torch.backends.cuda.matmul.allow_tf32 = True
    else:
        torch.set_num_threads(min(4, os.cpu_count() or 1))
    # 必须用 9 通道 inpaint UNet：拿 4 通道基模 + controlnet-inpaint 当普通 txt2img 跑，
    # 模型会把 control hint 里的灰色原样复制出来（实测整块头变成灰椭圆）。
    pipe = StableDiffusionInpaintPipeline.from_pretrained(
        INPAINT_DIR,
        torch_dtype=torch.float16 if use_cuda else torch.float32,
        local_files_only=True,
        variant="fp16" if os.path.isfile(os.path.join(
            INPAINT_DIR, "unet", "diffusion_pytorch_model.fp16.safetensors"
        )) else None,
        safety_checker=None,
        requires_safety_checker=False,
    )
    pipe.scheduler = UniPCMultistepScheduler.from_config(pipe.scheduler.config)
    pipe.to("cuda" if use_cuda else "cpu")
    pipe.enable_vae_slicing()

    ip_ready = False
    if use_ip and os.path.exists(os.path.join(IP_DIR, "ip-adapter_sd15.bin")):
        try:
            # 必须在 enable_attention_slicing 之前挂 IP-Adapter：
            # slicing 会把 attention processor 换成 SlicedAttnProcessor，
            # 而 IP-Adapter 重建 processor 时按旧签名调用会报 slice_size 缺失。
            pipe.load_ip_adapter(IP_DIR, subfolder="", weight_name="ip-adapter_sd15.bin")
            ip_ready = True
        except Exception as exc:  # IP-Adapter 缺件时降级为纯文字引导
            print(f"[warn] IP-Adapter 加载失败，改用文字引导：{exc}", file=sys.stderr)
    if use_cuda and not ip_ready and os.environ.get("GEN_NO_SLICE") != "1":
        # 不用 IP-Adapter 时开 slicing 省显存；用了就跳过，否则会把 IP processor 覆盖掉。
        pipe.enable_attention_slicing()
    return pipe, ip_ready


def make_control(base: Image.Image, mask: Image.Image, color: int = 128) -> tuple[Image.Image, Image.Image]:
    """构造「原图 + 待重绘区域涂灰」的对照图，仅用于调试可视化。"""
    b = np.asarray(base).astype(np.uint8).copy()
    m = (np.asarray(mask) > 127)
    b[m] = color
    return Image.fromarray(b), Image.fromarray((m * 255).astype(np.uint8))


def _variant_path(path: str, index: int) -> str:
    """给第 index 个候选生成独立输出路径，第 0 个沿用原路径保持兼容。"""
    if index == 0:
        return path
    stem, ext = os.path.splitext(path)
    return f"{stem}_{index}{ext}"


def run(job: dict) -> dict:
    import torch
    from diffusers.utils import logging as dlog

    dlog.set_verbosity_error()

    t0 = time.time()
    base = Image.open(job["base"]).convert("RGB")
    mask = Image.open(job["mask"]).convert("L")
    if mask.size != base.size:
        mask = mask.resize(base.size, Image.NEAREST)

    src_w, src_h = base.size
    # 生成侧尺寸：长边压到 768 附近，保持长宽比
    requested_size = float(job.get("size", 768))
    long_edge = requested_size if torch.cuda.is_available() else min(384, requested_size)
    scale = min(1.0, long_edge / max(src_w, src_h))
    gen_w = snap(int(round(src_w * scale)))
    gen_h = snap(int(round(src_h * scale)))

    base_g = base.resize((gen_w, gen_h), Image.LANCZOS)
    mask_g = mask.resize((gen_w, gen_h), Image.LANCZOS)
    _, mask_bin = make_control(base_g, mask_g)

    pipe, ip_ready = build_pipe(job.get("use_ip", True))
    if ip_ready:
        pipe.set_ip_adapter_scale(float(job.get("ip_scale", 0.6)))

    kwargs = dict(
        prompt=job["prompt"],
        negative_prompt=job.get("negative") or NEGATIVE,
        image=base_g,
        mask_image=mask_g,
        num_inference_steps=int(job.get("steps", 28)),
        guidance_scale=float(job.get("guidance", 6.5)),
        # strength 越低越贴着原图结构改，越高越放任模型重画
        strength=float(job.get("strength", 1.0)),
    )
    ref_path = job.get("ref")
    if ip_ready and ref_path and os.path.exists(ref_path):
        kwargs["ip_adapter_image"] = Image.open(ref_path).convert("RGB")

    # 一次加载模型跑多个种子，避免重复加载（每次加载约 20 秒）。
    seeds = job.get("seeds") or [job.get("seed", 1234)]
    seeds = [int(s) for s in seeds][: int(job.get("max_variants", 4))] or [1234]
    m = mask.filter(ImageFilter.GaussianBlur(2.0))
    alpha = np.asarray(m).astype(np.float32) / 255.0
    alpha = np.clip((alpha - 0.08) / 0.84, 0, 1)[..., None]

    outs: list[str] = []
    raws: list[str] = []
    for i, seed in enumerate(seeds):
        kwargs["generator"] = torch.manual_seed(seed)
        gen = pipe(**kwargs).images[0]
        # 回贴：生成图放大回原尺寸，只按 mask 混合，mask 外 100% 用原图像素
        gen_full = gen.resize((src_w, src_h), Image.LANCZOS)
        out = np.asarray(gen_full).astype(np.float32) * alpha + np.asarray(base).astype(np.float32) * (1 - alpha)
        out_img = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
        out_path = _variant_path(job["out"], i)
        out_img.save(out_path)
        outs.append(out_path)
        if job.get("dump_raw"):
            raw_path = _variant_path(job["dump_raw"], i)
            gen_full.save(raw_path)
            raws.append(raw_path)

    return {
        "ok": True,
        "out": outs[0],
        "outs": outs,
        "raws": raws,
        "seeds": seeds,
        "gen_size": [gen_w, gen_h],
        "ip_adapter": ip_ready,
        "elapsed": round(time.time() - t0, 2),
        "mask_ratio": round(float((np.asarray(mask_bin) > 127).mean()), 3),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    args = ap.parse_args()
    with open(args.job, "r", encoding="utf-8") as fh:
        job = json.load(fh)
    try:
        result = run(job)
    except Exception as exc:  # 把异常交给调用方，避免子进程静默死掉
        import traceback

        traceback.print_exc()
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print("@@RESULT@@" + json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
