# QuotaPulseWindows

`QuotaPulseWindows` 是 `QuotaPulse` 的 Windows 独立仓库版本，当前聚焦一个可直接运行的 MVP：

- 支持 `MiniMax` API 配额查询
- 支持 `智谱 AI` Token / MCP 配额与历史趋势查询
- 支持双来源切换、默认焦点来源、刷新间隔配置
- 支持本地打包为单文件 `exe`

当前暂不支持：

- `Codex` 本机登录态
- `Antigravity` 本机登录态
- 自动更新
- 已验证的正式 `.msi` 安装包链路

## 技术方案

本项目使用：

- `Python 3.9+`
- 标准库 `tkinter`
- 可选 `PyInstaller` 打包

这样做的目标是先以最小依赖把 Windows 版桌面体验落地，而不是先引入额外的前端或 Rust 构建链。

## 文件结构

```text
QuotaPulseWindows/
├── app.py
├── quota_client.py
├── ui.py
├── run_windows.bat
├── build_windows.bat
├── .gitignore
├── README.md
└── CHANGELOG.md
```

## 本地运行

进入仓库后直接运行：

```bat
run_windows.bat
```

或者：

```bat
python app.py
```

## 配置说明

程序会保存以下内容：

- MiniMax API Key
- MiniMax 默认模型
- 智谱 API Key
- 默认焦点来源
- 刷新间隔
- MiniMax 的本地趋势缓存

默认配置目录：

- Windows：`%APPDATA%\QuotaPulseWindows\config.json`

也支持通过环境变量覆盖：

```bat
set QUOTAPULSE_CONFIG_DIR=D:\temp\qp-config
```

## 打包 exe

先安装 `PyInstaller`：

```bat
py -m pip install pyinstaller
```

然后运行：

```bat
build_windows.bat
```

脚本会尝试产出：

- `dist\QuotaPulseWindows.exe`

## 当前功能口径

### MiniMax

- `5h 剩余`
- `本周剩余`
- 百分比型额度窗口，兼容 `total_count = 0` 但 `remaining_percent` 有效的新版 MiniMax 返回
- 积分余额，优先使用 `balance_breakdown.total_balance`
- 刷新时间
- 模型选择

### 智谱 AI

- 多窗口 `TOKENS_LIMIT`
- `MCP 月度` 圆环
- 套餐 `level` 标签
- `Total Tokens / API Calls / 模型粒度` 历史趋势

## 后续建议

推荐后续按这个顺序继续推进：

1. 在 Windows 真机验证 GUI 启动
2. 用真实 API Key 联调 `MiniMax / 智谱`
3. 验证 `PyInstaller` 产物
4. 再考虑 `.msi` 和自动更新链路
