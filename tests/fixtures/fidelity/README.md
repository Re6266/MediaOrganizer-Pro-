# 保真合成测试素材

本目录随仓库提供 3 张 AI 生成的写实样张（无真实人物肖像）：

- `base.png`：正脸闭嘴
- `reference.png`：同一人露齿笑
- `different-person.png`：另一人露齿笑

`tests/test_fidelity.py` 默认读取本目录；如需换成自己的授权素材，可用环境变量 `MEDIA_ORGANIZER_FIDELITY_FIXTURES` 指向其他目录。素材缺失时测试会显式报告跳过，不会伪装通过。
