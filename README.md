# WebAssistant · 视觉浏览器自动化

内置浏览器（Edge / WebView2 内核）+ 支持视觉的模型（DeepSeek / OpenCode Go / OpenCode Zen / 任意 OpenAI 兼容接口）：
你写网址和一句任务，它自己截图、规划点击区域、按像素点按钮、输入文字、滚动，直到把结果读出来。

界面为深色工业风（黑底 + 工业黄点缀），PySide6 + WebView2。

## 快速开始

1. 下载 Release 里的 `WebAssistant-<版本>.zip`，解压后双击 `WebAssistant.exe`（保留旁边的 `_internal`）。
2. 左侧起始页 / 地址栏打开网址；右上角齿轮进设置选服务商、填 API Key（也可留空用环境变量 / `.env`）。
3. 右侧写任务，点「开始执行」或 Ctrl+Enter。
4. 日志实时显示每一步；切到「步骤截图」看模型看到的画面；运行记录在「运行目录」。

## 功能

- **四种识别模式**：混合视觉 / 视觉标注 / 元素列表 / 纯视觉
- **任务方案**：多套方案保存任务与执行设置
- **多视频支持**：一页两个视频也能分别识别、倍速、静音（`【视频1】【视频2】`）
- **自动更新**：启动检查 + 设置里手动检查，渠道可选 xget 加速 / GitHub 直连
- **更新公告**：版本变化或新用户首次启动弹一次
- **从 Edge 同步登录**：一键临时关闭 App-Bound 加密 → 打开 Edge 登录 → 读出 v10 cookie 合并 → 自动还原策略（可能不稳定，慎用）
- **本机同步**：启动时自动合并 Edge/Chrome 的可解 cookie 与浏览历史（v20 加密的跳过）
- **本地数据目录可改**：设置 → 本地数据 → 更改位置
- **网页收藏**：面板顶部收藏栏，点按钮直接跳转；「＋ 收藏」添加当前/任意网址，右键可删
- **暗色 / 明亮双主题**：默认明亮，右上角 ☀ / ☾ 一键切换（暗色=方舟风黑黄），自动记住
- **反检测**：隐藏 WebView2 指纹、Sec-CH-UA 覆盖、空闲鼠标移动等

## 快捷键

Ctrl + L 地址栏 / Ctrl + Enter 开始 / Ctrl + B 收起面板 / Ctrl + , 设置 / F1 使用说明 / F5 刷新 / Alt + ←→ 前进后退 / Alt + Home 起始页

## 数据目录

默认 `%LOCALAPPDATA%\WebAssistant`（旧版 `WebPilot` 目录首次启动会自动迁移）。
优先级：`WEBASSISTANT_DATA_DIR` 环境变量 > 程序目录 `data_dir.txt` > 默认。

## 构建

```bash
pip install PySide6 pythonnet websocket-client cryptography pyinstaller
pyinstaller --noconfirm --clean --windowed --name WebAssistant --icon assets/app.ico \
  --add-data "assets;assets" --add-data "vendor/webview2;vendor/webview2" \
  --collect-all pythonnet --collect-all clr_loader \
  --hidden-import clr --hidden-import localcookies --hidden-import edgecookies \
  --hidden-import updater --hidden-import styles --hidden-import smoke run.py
```

推送 `v*` tag 会触发 `.github/workflows/release.yml` 打包并发布 Release。
