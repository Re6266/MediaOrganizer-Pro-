# 区域迁移测试素材

本目录随仓库提供 3 张 AI 生成的写实样张（无真实人物肖像）：

- `base.png`：人像底图
- `hair-reference.png`：发色参考
- `clothes-reference.png`：衣服颜色参考

`tests/test_region_transfer.py` 默认读取本目录；可用环境变量 `MEDIA_ORGANIZER_REGION_FIXTURES` 覆盖为自己的授权素材。素材缺失时测试显式跳过，不会伪装通过。
