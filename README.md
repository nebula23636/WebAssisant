# webassistant · 网页操作助手

在内置的 Edge WebView2 浏览器中打开网页，输入任务，让模型根据页面元素或截图选择下一步操作。支持 DeepSeek、OpenCode Go、OpenCode Zen 和兼容的自定义接口。纯 DOM 模式无需图片输入。

[下载 Windows 版](https://github.com/nebula23636/WebAssisant/releases/latest) · [版本说明](RELEASE_NOTES.md)

## 快速开始

1. 下载 Release 里的 `WebAssistant-<版本>.zip`，解压后双击 `WebAssistant.exe`（保留旁边的 `_internal`）。
2. 左侧起始页 / 地址栏打开网址；右上角齿轮进设置选服务商、填 API Key（也可留空用环境变量或本应用数据目录的 `.env`）。
3. 右侧写任务，点「开始执行」或 Ctrl+Enter。
4. 日志实时显示每一步；有截图时可在「步骤截图」中查看。运行记录在「运行目录」。

## 功能

- **识别模式**：视觉标注（新方案默认）/ 纯 DOM · 无图 / 按需视觉 / 混合视觉 / 元素表＋原图（原“元素列表”）/ 纯视觉
- **用量控制**：历史回放默认关闭；执行设置可设请求上限与 Token 上限。每次任务的 `usage.jsonl` 记录请求、步数、模式、图片数、可用的输入/输出、缓存及推理 Token。未返回的数据为 `null`，不能按零计费。
- **任务方案**：多套方案保存任务与执行设置
- **多视频支持**：一页两个视频也能分别识别、倍速、静音（`【视频1】【视频2】`）
- **自动更新**：启动检查 + 设置里手动检查，渠道可选 xget 加速 / GitHub 直连
- **更新公告**：版本变化或新用户首次启动弹一次
- **本地数据目录可改**：设置 → 本地数据 → 更改位置
- **网页收藏**：面板顶部收藏栏，点按钮直接跳转；「＋ 收藏」添加当前/任意网址，右键可删
- **暗色 / 明亮双主题**：默认明亮，右上角 ☀ / ☾ 一键切换（暗色=方舟风黑黄），自动记住

### 浏览器数据

本版仅使用应用自己的 WebView2 配置，不从外部浏览器导入登录信息或历史记录。需要账号时在内置浏览器中登录。开始任务后会向选定服务商发送页面文字和当前模式需要的图片，请先确认内容可以共享。

## 模型开销

- 新方案：视觉标注，回放 0 张。已保存方案保留模式和回放设置。想对旧方案启用节省配置，在任务面板选“视觉标注”，执行设置中将回放设为“关闭”。
- 纯 DOM 不调用截图接口，不会自动发图。按需视觉先看页面文字和元素；没有信息时直接用一张标注图，模型请求 `inspect` 时另起一步补图。两者均不回放。图像任务可主动选混合视觉；两图相同只发一张。
- “请求上限”默认跟随最大步数，重试也计数。达到步数或请求上限就不会继续请求。Token 由服务商响应后结算，最后一次可能超过设置值；开启上限但无法取得完整用量时不再继续。它不是人民币或美元硬限额。
- 运行目录的提示词文件保存任务与当前页文字，不包含整个请求。`usage.jsonl` 只记录统计；`agent.log`、截图和提示词可能包含页面和任务信息。费用以服务商实际账单为准。

## 快捷键

Ctrl + L 地址栏 / Ctrl + Enter 开始 / Ctrl + B 收起面板 / Ctrl + , 设置 / F1 使用说明 / F5 刷新 / Alt + ←→ 前进后退 / Alt + Home 起始页

## 数据目录

默认 `%LOCALAPPDATA%\WebAssistant`（旧版 `WebPilot` 目录首次启动会自动迁移）。
优先级：`WEBASSISTANT_DATA_DIR` 环境变量 > 程序目录 `data_dir.txt` > 默认。

## 构建和验证（Windows）

```powershell
python -m pip install PySide6 pythonnet pyinstaller
python -m unittest discover -s tests
python -m PyInstaller --noconfirm --clean WebAssistant.spec
.\dist\WebAssistant\WebAssistant.exe --selftest
```

自检使用本地网页和独立的临时数据目录，不需要模型密钥。推送与 `updater.py` 版本一致的 `v*` 标签后，GitHub Actions 先运行测试，再构建 Windows 程序、打包并发布 Release。
