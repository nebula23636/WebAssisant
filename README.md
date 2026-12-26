# WebPilot · DeepSeek 视觉浏览器自动化

内置浏览器（Edge / WebView2 内核）+ DeepSeek 视觉模型：你写网址和一句要求，它自己截图、规划点击区域、按像素点按钮、输入文字、滚动，直到把结果读出来。

```
你填：网址 https://www.baidu.com
      要求 “搜索今日天气，读出第一条结果的标题和温度”
它做：截图 → 标注可点击区域 → DeepSeek 选目标 → 真实鼠标点击 → 读页面 → 输出答案
```

## 快速开始

1. 双击 `run.bat` 启动（第一次如果提示缺少 .venv，先双击 `setup.bat` 装依赖）。
2. 上方填网址，点「打开」。
3. 右侧写任务要求，点「开始执行」（或 Ctrl+Enter）。
4. 运行日志实时显示每一步的思考、选中的元素编号、点击坐标；`runs/` 里保存每一步的标注截图和完整提示词。

API Key：留空时自动读取环境变量 `DEEPSEEK_API_KEY`（或 `%LOCALAPPDATA%\WebPilot\.env`），也可以直接填在输入框里（保存到 `%LOCALAPPDATA%\WebPilot\settings.json`）。

## 为什么用 WebView2 而不是 QtWebEngine

PySide6 自带的 QtWebEngine 是**无专利编解码器**构建：实测 `canPlayType('video/mp4; codecs="avc1..."')` 返回空、`MediaSource.isTypeSupported` 为 false，也就是 H.264 / H.265 / AAC 全不支持，国内视频站（HLS/fMP4 + H.264）一律显示「视频无法播放」。

WebView2 用系统 Edge 内核（Win11 自带运行时），编解码器与 Edge 一致，实测 H.264/AAC/MP4 正常播放，并且自带 CDP：
- 截图：`Page.captureScreenshot`（窗口被遮挡也能截）
- 点击：`Input.dispatchMouseEvent`（浏览器级真实输入，不是 `element.click()`）
- 输入：`Input.insertText`（中文/输入法没问题）
- 页面脚本：`ExecuteScriptAsync`

## 三种点击方式

| 方式 | 原理 | 适用 |
| --- | --- | --- |
| **视觉标注（默认）** | 把可点击元素用编号红框画在截图上，DeepSeek 看图选编号，再按该元素的像素中心点击 | 绝大多数网页，最稳最快 |
| **DOM 元素表** | 底层 DOM 直接找可点元素（选择器 + 可见性 + 遮挡检测），只把编号表发给模型，截图保持原样不画框 | 不想让红框遮挡画面、元素有清楚文字的站点 |
| **纯视觉坐标** | 不给元素表，DeepSeek 直接看图输出目标区域的 bbox（0-1000 归一化），点 bbox 中心 | 画布、视频控件、图片地图、无 DOM 的控件；会开启模型思考，慢一些 |

## 上下文（模型每一步看到什么）

- 任务要求、当前页面（URL / 标题 / 滚动位置 / 元素表 / 视口文字）、当前截图；
- **【最近动作】最近 20 步**：动作 + 目标 + 当时的想法 + 是否跳转了页面（超过 30 步的老记录丢弃）；
- **【工作笔记】note**：模型自己维护的进度摘要（例如“第 3 个视频 11:02/12:26，1.5 倍速，已答 2 题”），会一直带着，不受动作窗口限制；每次更新都会写进 `runs\<时间>\note.txt`；
- **配置方案**：面板顶部「配置方案」下拉，`＋` 把当前设置另存为新方案、`－` 删除。每个方案独立保存：提示词、点击方式、最大步数、等待策略、回放步数、保持控制条、隐藏指纹、虚拟鼠标、思考模式、逐次确认。切换方案整套生效（API key / base_url / 模型是全局的）。
- **新窗口页**：站点用 `window.open` / `target=_blank` 打开的新页面，会在同一视图里打开（注入的 `window.open` 垫片 + WebView2 `NewWindowRequested` 兜底），自动化上下文和登录态都不会丢。
- **三种看图方式**：
  - `混合（推荐）`：**图1 标注图**（红框+编号，点哪个用哪个 id）+ **图2 原图**（无框，用来看对勾/进度环/高亮等颜色状态）+ 元素表。适合智慧树这种"状态靠颜色、点击靠编号"的页面。
  - `视觉标注`：只发标注图 + 元素表（省一张图）。
  - `DOM 元素表`：只发原图 + 元素表（不画框）；`纯视觉坐标`：只发原图，模型自己给 bbox。
- **滚动**：整页滚动之外，还能滚“区域”。页面里能滚的容器（右侧视频列表、聊天框）会以 `(可滚动区域 可视高/内容高)` 出现在元素表里（标注模式是蓝虚线框），把它的 id 给 scroll，滚轮就只发在那块区域上，不会误滚整页。
- **截图上下文**：默认回放最近 2 步的截图（可设 0~6）。它是以多轮消息（user 图 + assistant 动作）追加的，前缀保持稳定，能命中 DeepSeek 的 prompt cache——日志里会显示 `cache 命中 / 未命中`，命中部分按缓存价计费。设为 0 就只发当前截图。

## 界面说明

- **最多 N 步**：1~300，默认 20。防止死循环；连续 3 次相同动作无进展会自动停止。
- **保持视频进度条/控制条显示**（默认勾选）：每 1.5 秒在视频上抖一下鼠标，并强制显示原生 `<video>` 和常见播放器的控制条，截图里能一直看到播放进度（刷课时长、核对倍速都有用）。没有视频的页面不做任何事。
- **等待时间由模型决定**（默认勾选）：模型每次动作都会给 `wait`，范围 0.3 秒~1 小时，点链接预估 2~3 秒、局部刷新 0.6~1 秒、视频起播 3~5 秒；蹲点抢购、等冷却/倒计时可以给几分钟到 1 小时。程序还会等页面真正加载完成再截图；等待 ≥1 秒时面板里会显示「⏳ 等待中 剩余 mm:ss / 共 mm:ss」和进度条，随时可按「停止」中断。取消勾选则用「ms 兜底」的固定值。
- **每次点击前人工确认**：勾选后每步弹窗确认，适合危险操作（付款、删除）。
- **运行目录**：打开本次运行的截图/提示词目录。「最近一帧」缩略图点开可看标注图。

## 文件结构

```
webpilot/
  run.py        入口（GUI / --selftest 无人值守自检）
  ui.py         主窗口：任务面板、日志、浏览器容器
  browser.py    WebView2 内核：嵌入 Qt、CDP 截图/点击/输入、导航事件
  core.py       截图标注、DOM 探测、提示词、DeepSeek 调用、动作执行
  vendor/webview2/  Microsoft.Web.WebView2.*.dll + WebView2Loader.dll
  run.bat       启动
  setup.bat     首次安装依赖（PySide6 + pythonnet）
  runs/         每次运行的截图与提示词
  data/wv2/     浏览器配置、缓存、Cookie（保留登录态）
```

用户数据（设置、Cookie、每次运行的截图）**不在软件目录**，统一放在：

```
%LOCALAPPDATA%\WebPilot\
  settings.json     界面设置、API Key
  .guide_seen       看过首次说明的标记
  data\wv2\        浏览器配置、缓存、Cookie（保留登录态）
  runs\             每次运行的截图、标注图、提示词、结果
```

老版本放在 `~/.webpilot` 和软件目录里的数据，第一次运行会自动搬过来（不删原件）。

自检（不用手点，跑完自动退出，返回码 0=成功）：

```
.venv\Scripts\python.exe -u run.py --selftest "https://www.baidu.com" "在搜索框输入今日天气，点百度一下，读出第一条结果标题" annotated
.venv\Scripts\python.exe -u run.py --selftest "https://www.w3schools.com/html/html5_video.asp" "播放页面里的视频，读出总时长" pure
```

## 打包成 exe

```
.venv\Scripts\pyinstaller --noconfirm --clean --windowed --name WebPilot ^
    --icon app.ico --add-data "app.ico;." ^
    --add-data "vendor/webview2;vendor/webview2" ^
    --collect-all pythonnet --collect-all clr_loader --hidden-import clr run.py
```

产物在 `dist\WebPilot\`（`WebPilot.exe` + `_internal\`，约 122MB，整个文件夹一起拷走）。
用户数据始终写到 `%LOCALAPPDATA%\WebPilot`，exe 目录保持干净（只有程序 + 源码 + 说明）。
`app.ico` 由 `build_icon.py` 生成。

## 会不会被反爬 / 风控识破

- **网络与指纹层**：真实 Edge 内核（WebView2），TLS / Canvas / WebGL / 字体和本机 Edge 一致；没有 `navigator.webdriver`，也没有 `--enable-automation`。
- **事件层**：点击是 CDP 注入的浏览器级输入（`isTrusted=true`），不是 `element.click()`。
- **虚拟鼠标**：浏览器里常驻一个虚拟光标位置。
  - 点击/滚动：从当前位置沿二次贝塞尔弧线滑到目标（smoothstep 缓动、8~26 个点、逐点 ±0.7px 抖动、8~22ms 间隔），到位后随机停 50~140ms 再按下，落点再 ±4px 抖动。
  - **任务运行期间持续微动**：每 110~300ms 走一小步（带惯性、单步 <3px），围着最后一次点击点 29px 内游走；模型思考、等 API、长时间等待时也不停。收到点击命令时立刻让路（鼠标锁），点完从新位置继续。
  - 视频页面：把“驻留点”设在视频控制条上，页面一直有鼠标在上面 → 进度条/控制条不自动隐藏。
- **页面一变就醒**：注入的监视器盯着「新增或刚变可见的弹窗」——class/id 命中 `dialog|modal|popup|layer|mask|toast|alert|弹窗|题目`，或者 `position:fixed` 且 `z-index ≥ 900`、面积 ≥ 160×60；再加上视频 `ended`、URL 跳转、原生 `alert/confirm`（走 CDP 事件，自动点掉）。Agent 每 0.7 秒读一次变化计数，**等待中出现就立刻打断**（实测 60 秒的等待被弹窗在 3 秒内唤醒），重新截图判断，不用等 wait 走完。
- **视频控制**：原生 `<video>` 的控制条是浏览器内部绘制的，元素表里没有，所以提供 `play / pause / speed / seek` 动作直接操作视频对象，页面状态里带 `【视频】t/dur/倍速/是否暂停/已缓冲`。
- **WebView2 指纹**：默认在页面脚本执行之前抹掉 `window.chrome.webview`（普通 Edge 没有这个对象），实测 `'webview' in window.chrome === false`，`chrome` 上只剩 Edge 本来就有的 `loadTimes/csi/app`。个别站点若依赖它，可取消勾选「隐藏 WebView2 指纹」。
- **行为层**：仍是最大破绽——固定流程、只在点击时才有鼠标活动、答题秒选、倍速记录，这些不是 JS 能完全掩盖的。
- **建议**：倍速别超过 1.5、答题别秒选、每次跑 1~2 个视频就停一段；遇到滑块/验证码程序会停下并报失败，不要硬刷。

## 已知限制

- 模型是 `deepseek-flash`（支持图片输入）。「模型思考」默认自动：标注模式关闭（快），纯视觉模式开启（准）；也可以强制开/关。开着时每步多 2~8 秒。
- 需要 WebView2 运行时：Win11 自带，Win10 装过 Edge 一般也有；缺失时程序会提示。
- 验证码、滑块、登录墙、DRM（Widevine）视频无法自动通过，会返回 fail 并说明原因。
- 只截当前视口，很长的页面靠模型主动 scroll；网页宽度小于桌面版布局要求时会出现横向滚动条（把窗口拉宽即可）。
- 金额/提交类操作建议勾选「每次点击前人工确认」。
