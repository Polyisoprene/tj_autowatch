# 原始版本（已废弃）

这里保留了早期基于 Playwright + ddddocr 的实现，仅供对照参考。

- `a.py` — Playwright 登录 + 点击播放
- `b.py` — 在 a.py 基础上增加 takeRecordByToken 伪造上报
- `c.py` — 无关的访客二维码遍历工具

**这些脚本已不再使用**，原因见仓库根目录 README 的「平台规则」一节：
- 依赖浏览器（占用高）
- 依赖 ddddocr（体积大）
- `b.py` 的快速上报逻辑在现行服务端会返回 `-2 进度记录异常`

现在的实现是 `auto_watch/` 包。
