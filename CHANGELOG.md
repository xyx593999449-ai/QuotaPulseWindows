# Changelog

## [Unreleased]

### Changed

- 调整 MiniMax `coding_plan/remains` 解析逻辑：当 `total_count = 0` 但接口返回 `current_interval_remaining_percent` / `current_weekly_remaining_percent` 时，按百分比展示剩余额度。
- MiniMax 数量型窗口改为按“剩余 / 总量”展示，并增加积分余额的非阻塞读取，优先使用 `balance_breakdown.total_balance`。

### Added

- 初始发布 `QuotaPulseWindows` 独立仓库骨架
- 新增基于 `tkinter` 的 Windows 桌面界面
- 新增 `MiniMax + 智谱 AI` 配额查询能力
- 新增 `run_windows.bat` 本地启动脚本
- 新增 `build_windows.bat` 单文件 `exe` 打包脚本
