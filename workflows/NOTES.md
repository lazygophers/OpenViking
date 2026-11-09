# NOTES

## 用户的世界(2026-11-08)

- 本机常跑一个 OpenViking server(14002/18790 端口),是 pipx 安装的,不是本仓库工作副本;repo 侧改动要 `pipx reinstall openviking` 才生效(AGENTS.md)。
- 现状日志位置(第 4 类可信源):
  - bot 日志默认 `<storage>/bot/logs/vikingbot.log`,解析逻辑在 `openviking/server/bootstrap.py:121-140`(`_resolve_default_bot_log_dir`)
  - traces 写 `~/.openviking/logs/traces.jsonl`(`openviking/server/config.py:211`)
  - 本机实测:`~/.openviking/logs/` 与 `/tmp/openviking` 目前都不存在;pipx 服务的实际日志路径待确认。
- temp dir:`tempfile.gettempdir()`(Python)/`std::env::temp_dir()`(Rust)在 macOS 返回 $TMPDIR(每用户私有路径 /var/folders/...),不是 /tmp;macOS 系统会清理 $TMPDIR 里 3 天未访问的文件。

## 术语(待 grilling 定稿)

- 「日志」:待定范围——server 主日志 / bot 日志 / traces / usage reporter 文件
- 「temp dir 的 openviking 目录」:待定 = $TMPDIR/openviking 还是 /tmp/openviking
