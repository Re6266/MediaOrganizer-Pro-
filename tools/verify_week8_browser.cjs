// Local acceptance replay. Install Playwright or set MEDIA_ORGANIZER_PLAYWRIGHT to its module directory.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.MEDIA_ORGANIZER_PLAYWRIGHT || "playwright");

const root = path.resolve(__dirname, "..");
const data = path.join(root, "data", "week8-demo");
const artifacts = path.join(data, "browser-evidence");
const url = process.env.MEDIA_ORGANIZER_DEMO_URL || "http://127.0.0.1:8519";

async function main() {
    await fs.mkdir(artifacts, { recursive: true });
    const browser = await chromium.launch({
        executablePath: process.env.MEDIA_ORGANIZER_EDGE,
        headless: true,
    });
    try {
        const context = await browser.newContext({
            viewport: { width: 1440, height: 900 },
            recordVideo: { dir: artifacts, size: { width: 1440, height: 900 } },
        });
        const page = await context.newPage();
        const problems = [];
        page.on("pageerror", error => problems.push(error.message));
        page.on("console", message => {
            if (["warning", "error"].includes(message.type())) problems.push(message.text());
        });
        const save = async (name) => {
            assert.equal(await page.locator('[data-testid="stException"]').count(), 0);
            await page.screenshot({ path: path.join(artifacts, name + ".png") });
            await page.waitForTimeout(1600);
        };
        const go = async (name) => {
            await page.getByRole("link", { name }).first().click();
            await page.waitForTimeout(900);
        };
        const click = async (name) => page.getByRole("button", { name, exact: true }).first().click();
        const visible = async (text, timeout = 30000) => page.getByText(text).first().waitFor({ timeout });

        try {
            await page.goto(url);
            await visible("MediaOrganizer-Pro");
            await save("01-首页");

            await go("本地扫描");
            const folder = page.getByRole("textbox", { name: "文件夹路径" });
            await folder.fill(path.join(data, "samples"));
            await folder.press("Tab");
            // A full first pass also makes repeated recording deterministic.
            await page.getByText("强制重扫", { exact:true }).click();
            await click("开始扫描");
            await visible(/扫描完成：成功 [1-9]\d* 个，失败 0 个/);
            await save("02-首次扫描");
            await page.getByText("强制重扫", { exact:true }).click();
            await click("开始扫描");
            await visible(/未变化跳过 [1-9]\d*/);
            await page.getByText("最近扫描记录", {exact:true}).click();
            await save("03-增量复扫");

            await go("重复检测");
            await click("开始检测并保存结果");
            await visible(/已保存的检测结果|完全重复组/);
            await save("04-重复与相似检测");

            await go("照片分组");
            await visible("缩略图大小");
            await page.getByRole("button", { name: "查看详情", exact:true }).first().waitFor();
            assert.ok(await page.getByRole("button", { name: "查看详情", exact:true }).count() <= 12);
            await save("05-分页照片库");

            await go("AI 合成");
            await page.getByRole("tab", { name: "4. 精细融合" }).click();
            await click("生成本地融合结果预览");
            await click("正式保存到合成结果库");
            await save("06-合成入口");
            await go("选片导出");
            await visible(/照片选片|合成作品/);
            await page.getByRole("button", { name: /查看作品/ }).first().click();
            await visible(/重新生成|来源/);
            await save("06b-合成结果与来源");
            await page.getByRole("tab", { name: "照片选片" }).click();
            await save("07-选片");

            await go("安全整理");
            await page.getByText("复制副本（源文件保留，仅复制一份）", { exact:true }).click();
            const target = page.getByRole("textbox", { name: "归档目标目录" });
            await target.fill(path.join(data, "archive-" + Date.now()));
            await target.press("Tab");
            await click("生成整理预览");
            await visible("② 确认与执行");
            await save("08-安全整理预览");
            await page.getByRole("tab", { name: "② 确认与执行" }).click();
            await page.getByText(/我已核对源路径/).click();
            await click("确认并执行");
            await visible(/整理完成|执行完成|SHA-256/);
            await save("09-安全整理结果");
            console.log("Browser replay completed at 1440×900.");
        } finally {
            await page.screenshot({ path: path.join(artifacts, "last.png") }).catch(() => {});
            console.log("Browser console warnings/errors:", JSON.stringify(problems));
            await context.close();
        }
    } finally {
        await browser.close();
    }
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
