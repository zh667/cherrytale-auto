# 架构约定（Architecture）

## 系统边界

```mermaid
flowchart LR
    User["用户 (MAA 风格 GUI / CLI)"] --> UI["ui / cli"]
    UI --> App["application (CrusadeRunner / Diagnostics)"]
    App --> Vision["vision (RapidOCR + Canvas裁切 + 调试叠加图)"]
    App --> Domain["domain (StateMachine + DiamondSafetyGuard + Rules)"]
    App --> Adapters["adapters (Win32 窗口/截图/点击 + 本地日志存储)"]
    Adapters --> Game["目标窗口 (游戏专用Chrome / CherryTale.exe)"]
```

- **输入**：游戏窗口像素帧（BGRA/RGB）、用户配置参数、`configs/crusade_zhcn.json` 规则文件。
- **核心决策**：全部在 `domain/` 完成（纯 Python，无平台副作用，可 100% 离线复现与单测）。
- **外部副作用**：严格隔离在 `adapters/`（Win32 截图、窗口鼠标消息发送、本地调试图片和日志落盘）。

## 模块与公开契约

| 模块 | 负责什么 | 不负责什么 | 公开入口 / 核心契约 | 使用方 |
|---|---|---|---|---|
| `domain` | 数据模型、讨伐状态机、双层钻石护栏、规则配置加载 | 任何截图、OCR 推理、鼠标发送、GUI 渲染 | `CrusadeStateMachine`, `DiamondSafetyGuard`, `load_crusade_rules`, `RunConfig`, `ActionPlan` | `application`, `vision`, `adapters`, `ui`, `tests` |
| `vision` | RapidOCR 封装、游戏画布边界探测、帧变化指纹、标注调试图绘制 | 窗口枚举、输入发送、状态跳转策略 | `OcrEngine`, `detect_game_viewport`, `compute_frame_hash`, `render_debug_overlay` | `application` |
| `adapters` | Win32 窗口发现、DPI 感知、屏幕信息、`PrintWindow` 截图、`PostMessage`/前台点击、本地快照日志存储、找 Chrome 并启动专用窗口（`chrome_launcher`） | 状态判断、安全策略决策 | `Win32WindowAdapter`, `WindowCandidate`, `RunStorage` | `application` |
| `application` | 主运行循环、干跑模式、安全闸门强制执行、暂停/停止控制、`probe`/`capture`/`replay` 流程、问题包（`problem_bundle`）、打开专用游戏窗口（`game_window`） | 直接拼装 Win32 底层 ctypes、直接操作 Tk 控件 | `CrusadeRunner`, `probe_windows`, `capture_window_snapshot`, `replay_image` | `ui`, `cli` |
| `ui` | Fluent（BAAS 风格）桌面界面：`app`（主窗口）、`presets`（标题栏预设）、`run_control`（启停与事件）、`task_list` / `task_settings` / `run_panel`（主页三栏）、`pages` / `settings_page`（其他页）；`stage_selector_panel` / `inspector_page` 沿用旧控件，样式只作用在各自页面 | 业务规则与 Win32 API 细节 | `launch_gui()` | `cli` |
| `cli` | 命令行解析与各子命令入口 | 具体业务循环 | `main()` | `__main__`, `packaging/launcher.py` |
| `selftest` | 只读自检（路径、规则、识字模型、窗口、一次截图识字、主窗口） | 任何点击 | `run(out_path)` | `cli` |
| `app_paths` | 程序文件和数据文件放在哪（源码 / 打包 / 不可写时退到 `%LOCALAPPDATA%`） | 读写内容 | `configs_dir()`, `data_dir()`, `logs_dir()`, `captures_dir()`, `user_settings_path()` | 各层（只用标准库） |

## 依赖规则（由 `tests/test_architecture_bounds.py` 自动验证）

| 来源模块 | 允许依赖 | 禁止依赖 | 原因 |
|---|---|---|---|
| `domain` | 标准库、`pydantic` | `vision`, `adapters`, `application`, `ui`, `win32*`, `cv2`, `rapidocr*`, `tkinter`, `PIL` | 保证状态机与钻石护栏 100% 纯逻辑可测、零副作用 |
| `vision` | 标准库、`domain`、`numpy`、`cv2`、`PIL`、`rapidocr_onnxruntime` | `adapters`, `application`, `ui`, `win32*`, `tkinter` | 识别层不耦合窗口控制与界面 |
| `adapters` | 标准库、`domain`、`PIL`、`win32*`/`ctypes` | `vision`, `application`, `ui`, `tkinter` | 平台副作用层不耦合识别策略与业务编排 |
| `application` | `domain`, `vision`, `adapters` | `ui`, `tkinter` | 运行编排可在 CLI / GUI / 测试中复用 |
| `ui` | `domain`, `application`, `PySide6`, `qfluentwidgets`, `PIL` | `adapters`, `vision`, `win32*`, `cv2`, `rapidocr*`, `tkinter` | UI 只通过 `application` 驱动与订阅状态 |

## 关键状态和数据流

| 状态/数据 | 权威来源 | 可写入者 | 生命周期 |
|---|---|---|---|
| 规则配置 (`CrusadeRules`) | `configs/crusade_zhcn.json` | 启动时只读加载 | 单次运行不变 |
| 运行配置 (`RunConfig`) | GUI 表单 / CLI 参数 | 用户启动前配置（钻石护栏不可关闭） | 单次运行不变 |
| 推图运行态 (`RunStats`: 推关数、连续战败数、重连数、未知帧计时、上次动作) | `CrusadeStateMachine` 内部状态 | 仅 `CrusadeStateMachine.decide()` 更新 | 单次任务会话 |
| 停止信号 (`threading.Event`) | `CrusadeRunner` | GUI 停止按钮 / CLI Ctrl+C / 安全护栏 | 单次任务会话 |

## 关键运行场景（单次 Tick 闭环）

1. `CrusadeRunner` 调用 `adapters.Win32WindowAdapter.capture()` 获取当前帧。
2. `vision.OcrEngine` 运行本地 RapidOCR，产出带像素框和归一化坐标的 `list[OcrBox]`。
3. `domain.CrusadeStateMachine.decide(observation)` 先运行 **Layer 1 整屏消费/体力护栏**，再按声明式规则优先级匹配当前界面状态，产出 `ActionPlan`（`click` / `wait` / `stop`）。
4. 若 `ActionPlan.kind == "click"`，`CrusadeRunner` 在发送输入前强制调用 **`DiamondSafetyGuard.verify_click(observation, action)`**（Layer 2 点击邻域二次核查）。
   - 拦截触发 → 拒绝点击、写入安全拦截日志与调试图、立即以 `StopReason.DIAMOND_GUARD` 停机。
   - 若为 `--dry-run` → 仅输出计划动作与标注图，不发任何输入。
   - 放行且非干跑 → 调用 `Win32WindowAdapter.click()` 发送后台（或前台回退）点击。
5. 通过回调向 GUI/CLI 推送状态更新、日志条目与标注预览帧。
