### 修复「开始答题」等 window.open 按钮点不动（回归修复）

- 1.4.0 重写浏览器层时删掉了 1.3.x 的 `window.open` 垫片与 `beforeunload` 拦截，导致优学院等站点「开始答题」这类 `<a onclick="window.open()">` + `document.write(表单)` 的按钮点了没反应。本版已恢复：
  - 无地址的 `window.open()` 返回假窗口对象（`document.write/writeln/close/location`），写入的表单/链接/地址在当前视图里完成，登录态和 SPA 上下文不丢；带地址的 `window.open(url)` 直接同页跳转。
  - `window.close()` / `window.opener` 回「作业考试」列表：从 sessionStorage 记住的 `webExamList` 地址回跳并刷新。
  - 恢复 `NO_UNLOAD_JS`（拦 beforeunload/unload 防「重新加载站点？」卡死）和 WebView2 `ScriptDialogOpening` 原生弹窗自动确认（不用 `Page.enable`，不增加 CDP 指纹）。
- 垫片全局名改用每次启动随机后缀、不可枚举（`__w<TAG>_o` 等），不再出现固定的 `__wpOpenShim` 等名字。
- 已用本地复现页实测：`<a onclick="window.open(); w.document.write(表单)">` 点击后正确进入答题页；`window.open('/url')` 同页跳转成功。
- 保留 1.4.2 的全部反检测与拟人鼠标改动。

### 指纹自洽性修补

- 移除 `navigator.userAgentData` 的 JS 覆写：品牌信息已由 CDP `Emulation.setUserAgentOverride` 的 `userAgentMetadata` 处理，实测 `userAgentData.brands` 与 `getHighEntropyValues().fullVersionList` 均为普通 Edge 品牌，getter 为原生 `[native code]`，`brands` 为 frozen 数组（此前是被替换的 `() => fake` 与普通数组）。
- `outerWidth` / `outerHeight` 的补边 getter 通过 `Function.prototype.toString` 伪装为原生访问器（此前 `get.toString()` 会直接露出 `return window.innerWidth + 16` 源码）。
- 动作后的等待间隔改为 `step_delay_ms` 的 0.7~1.35 倍随机抖动，不再固定 900ms。
- 保留 1.4.1 的全部反检测与拟人虚拟鼠标改动。

### 反检测回归与拟人操作

- 恢复 1.3.x 被移除的反检测：隐藏 `window.chrome.webview`、`navigator.userAgentData` 剔除 WebView2 品牌、`outerWidth/outerHeight` 补浏览器边框、CDP 覆盖 `Sec-CH-UA` 为普通 Edge 品牌表、`Emulation.setFocusEmulationEnabled` + `Page.setWebLifecycleState("active")`。
- 虚拟鼠标重做：二次贝塞尔轨迹（随机弧度 + smoothstep + 微抖动 + 偶发过冲回弹 + 随机停顿）、到位后悬停 60~220ms 再按下、按压时长 60~130ms 且按中带 1~2px 轻移、滚轮先移动再分段滚动。
- 空闲微动不再固定 2.5~6.5 秒抖一次：改为 9~26 秒的稀疏触发，且约一半时机不动。
- 注入页面的全局名（监视器/点击探针/保持控制条的 interval 与 style id）改为每次启动随机后缀并设为不可枚举，去掉固定的 `__wpWatch` / `__wpProbe` 命名。
- 保留 1.4.0 的按需视觉、纯 DOM、用量控制、独立 WebView2 数据目录等全部改动。

### 降低模型输入开销

- 新增 **纯 DOM · 无图** 与 **按需视觉**。前者不截图；后者通常先读取文字，必要时才补一张标注图。
- 新用户默认使用视觉标注，历史截图回放关闭。修复了回放设为 0 反而带上全部历史图的问题，重复画面也会去重。
- 任务面板显示请求数、图片数和已知 Token。可单独设请求上限和 Token 上限，运行目录新增 `usage.jsonl`。
- 修复等待中途唤醒绕过步数限制、格式重试漏记用量、返回上一页失败、连续滚动或切换焦点被误判为卡住等问题。

### 升级说明

已有方案会保留原来的模式和回放张数。希望减少图片输入时，可选「视觉标注」，将「回放截图」设为「关闭」。Token 按响应后返回的用量累计，最后一次请求可能超过设定值，费用以服务商账单为准。

本版使用应用自己的 WebView2 配置，不再导入其他浏览器的登录数据或历史记录，不再修改外部浏览器的保护设置。需要登录时，请在内置浏览器中完成。API Key 可在设置中填写，或使用对应环境变量、本应用数据目录下的 `.env`。

**Windows 用户**请下载下方 `WebAssistant-1.4.0.zip`，完整解压后运行 `WebAssistant.exe`，保留同目录的 `_internal`。不要下载 GitHub 自动生成的 Source code 包来直接运行。
