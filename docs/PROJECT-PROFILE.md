# 项目概况（Project Profile）

## 目标与阶段

- **项目解决的问题**：减少《樱境物语 / Cherry Tale》主线「讨伐」重复手工点击操作，在确保**不误花钻石、体力耗尽安全停机**的前提下，通过本地视觉识图与状态机实现半无人值守主线推进。
- **当前阶段**：原型开发 / V0.1（核心状态机、钻石护栏、Win32 适配层、MAA 风格桌面界面与离线测试就绪；需在用户交互桌面完成实机窗口与按钮样本校准）。
- **用户或调用方**：本地 Windows 桌面玩家（通过 `Start-CherryTaleAuto.cmd` 图形界面或 `python -m cherrytale_auto` CLI 调用）。
- **技术栈与运行环境**：Windows 10/11 + Python 3.11+（`pywin32`、`opencv-python`、`rapidocr-onnxruntime`、`pillow`、`pydantic`、标准库 `tkinter`）。

## 维护范围

| 路径或模块 | 类别 | 适用检查 | 不检查的内容及理由 |
|---|---|---|---|
| `src/cherrytale_auto/**` | 原创维护 | 单元测试、架构边界测试、可选 Ruff | 无 |
| `configs/crusade_zhcn.json` | 原创声明式配置 | Pydantic Schema 加载校验 | 无 |
| `tests/**` | 原创测试 | `unittest` / `pytest` | 无 |
| `docs/**`, `README.md`, `AGENTS.md` | 原创文档 | 人工核对与事实一致 | 不做自动语法检查 |
| `local_captures/`, `logs/` | 本机运行产物（已 gitignore） | 不入库、不检查 | 含本机游戏截图与运行日志 |

## 兼容与数据政策

- **需要兼容的契约**：
  - `configs/crusade_zhcn.json` 的配置结构（含版本号字段 `schema_version`）。
  - CLI 子命令：`gui`、`probe`、`capture`、`replay`、`run`。
  - 目标窗口：优先支持 Chrome 独立游戏窗口（Unity WebGL `1136x640` 16:9 画布），兼容本地 `CherryTale.exe` 窗口。
- **明确允许演进/调整的内容**：V0.1 阶段各状态的 ROI 比例框和 OCR 词表会随实机采集截图微调。
- **本地持久化**：仅保存本机调试截图（`local_captures/`）与运行日志（`logs/`），不存储任何游戏账号密码、Cookie 或 Token。

## 架构和验收入口

- 模块职责与依赖方向：[docs/ARCHITECTURE.md](ARCHITECTURE.md)
- 离线自动测试命令：
  ```powershell
  $env:PYTHONPATH = "src"
  python -m unittest discover -s tests -v
  ```
- 关键行为测试覆盖：
  - `tests/test_safety_guard.py`：钻石/储值/买体/礼包消费弹窗拦截与点击邻域拦截
  - `tests/test_state_machine.py`：主线讨伐全链路流转、战败阈值停机、体力不足停机、断线重连、无下一关、卡死超时
  - `tests/test_runner_integration.py`：端到端干跑与真实点击拦截集成
  - `tests/test_architecture_bounds.py`：自动 AST 检查模块依赖边界
- **必要的人工/真机验收**（受隔离终端限制，必须由用户在交互桌面运行）：
  1. `python -m cherrytale_auto probe` 验证 Chrome 后台 `PrintWindow` 截图非黑屏且 OCR 正常。
  2. 验证 `PostMessage` 后台点击是否被 Chrome WebGL 正确接收（若被拦截则切换前台安全模式或调整子窗口句柄）。
  3. 实际跑通 2–3 关主线讨伐（含剧情跳过、战斗结算点「下一关」），并人工验证体力不足/消费弹窗停机。
- **当前无法覆盖的范围**：未在真机桌面实测前，无法保证不同分辨率/DPI 下每个次要弹窗（如突发活动横幅）的关闭按钮位置一次命中，需通过 `capture` 收集 1 轮样本校准。

## 采用的规则及例外

- 采用原则：`project-standards/standards/CORE.md` v0.1。
- 例外清单：当前无例外。
