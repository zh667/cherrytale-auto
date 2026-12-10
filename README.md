# CherryTale Auto (`cherrytale-auto`)

> 《樱境物语 / Cherry Tale》本地视觉识图 + OCR + 状态机主线「讨伐」推进助手。  
> 参考 **MAA** 的三栏任务流桌面界面与声明式节点设计，主打 **纯本地界面交互、零协议伪造、硬编码钻石防误花护栏**。

---

## 核心特性

- **主线「讨伐」自动推进（首期核心）**：覆盖冒险入口、讨伐选关、开始战斗、剧情自动跳过、战斗中自动战斗/演出跳过监测、胜利后自动点「下一关」、章节结束与战败安全停机、断线重连恢复。
- **双层钻石消费硬护栏（Fail-Closed，不可关闭）**：
  1. **整屏拦截层**：检测到 `确认消费钻石`、`确认消费平台币`、`购买体力`、`购买讨伐次数`、`确认购买`、`立即购买`、`是否花费` 等消费确认弹窗时立即安全停机；促销礼包弹窗（`特惠礼包` / `推荐礼包` / `新手礼包` / `限时福利`）仅允许点击关闭/取消。
  2. **落点复核层**：每次发送鼠标点击前，再次检查目标坐标周围 OCR 文本，命中任何消费/充值/钻石关键词即硬拦截并留存调试截图。
- **体力不足安全停机**：默认遇到 `体力不足` / `购买体力` 立即安全停机（不花钻石，也不自动消耗背包体力药水）。
- **MAA 风格深色桌面界面**：左侧任务勾选队列与一键启动/干跑/停止，中间窗口连接与讨伐参数 + 锁定安全护栏面板，右侧实时画面缩略图（标注 OCR 与落点）+ 彩色日志流。
- **网页版优先 + PC 端预留**：优先适配独立后台 Chrome 窗口（`--disable-backgrounding-occluded-windows`），支持 `PrintWindow` 后台截图与 `PostMessage` 后台点击（并可切换前台安全模式），同时预留本地 `CherryTale.exe` 窗口适配。

---

## 快速开始

### 环境要求
- Windows 10 / 11
- Python 3.11+
- 依赖包：`numpy`、`opencv-python`、`pillow`、`pydantic`、`pywin32`、`rapidocr-onnxruntime`

```powershell
pip install -e .
```

### 1. 先做窗口连通诊断（推荐首次运行）
先打开你的游戏窗口（推荐「游戏专用Chrome」独立窗口，不最小化），然后执行只读诊断：

```powershell
# 扫描可用窗口、测试后台截图并做一次 OCR（不会点击游戏）
python -m cherrytale_auto probe
```

确认能清晰抓到游戏画面和中文 OCR 后，再试一次干跑（只识别与决策，不发点击）：

```powershell
python -m cherrytale_auto run --dry-run --max-ticks 10
```

### 2. 启动 MAA 风格桌面界面
双击仓库根目录的 `Start-CherryTaleAuto.cmd`，或命令行运行：

```powershell
python -m cherrytale_auto gui
```

### 3. 常用 CLI 命令
```powershell
python -m cherrytale_auto gui                        # 启动桌面 UI
python -m cherrytale_auto probe                      # 扫描窗口 + 测试后台截图与 OCR（零点击）
python -m cherrytale_auto capture --label stage      # 保存当前窗口截图与 OCR 文本到 local_captures/
python -m cherrytale_auto replay path/to/frame.png   # 离线回放任意截图，验证状态识别与护栏决策
python -m cherrytale_auto run --dry-run              # 干跑模式（只识别不点击）
python -m cherrytale_auto run --max-stages 10        # 实际推进最多 10 关
```

---

## 项目文档与验证

- 项目概况与维护边界：[docs/PROJECT-PROFILE.md](docs/PROJECT-PROFILE.md)
- 模块边界与依赖契约：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 游戏主线逻辑与文案核验记录：[docs/GAME-LOGIC-VERIFICATION.md](docs/GAME-LOGIC-VERIFICATION.md)
- 协作者 / Agent 约定：[AGENTS.md](AGENTS.md)

运行离线测试：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

---

## 免责声明与版权说明

- 本仓库**仅包含原创自动化工具源代码、脱敏规则配置与文档**，不包含、不分发任何游戏本体、解包素材、音频、配置表或反编译代码。
- 本工具仅基于本地屏幕图像识别与标准窗口输入事件辅助个人单人主线推图，不修改游戏内存、不伪造网络协议、不绕过任何认证或人机校验。
- 自动化操作仍可能违反游戏服务条款并存在封号风险，请在个人账号上审慎使用并自行承担后果；内置钻石护栏用于降低误点风险，但不构成绝对担保。
