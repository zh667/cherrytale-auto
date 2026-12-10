# CherryTale Auto (`cherrytale-auto`)

> 《樱境物语 / Cherry Tale》本地视觉识图 + OCR + 状态机主线「讨伐」推进助手。  
> 参考 **MAA** 的三栏任务流桌面界面与声明式节点设计，主打 **纯本地界面交互、零协议伪造、硬编码钻石防误花护栏**。

---

## 核心特性

- **主线「讨伐」智能推进（客户端 Prefab + 412 张配置表交叉核验）**：
  - 全链路覆盖：登录/大厅唤醒、冒险入口、第一部/第二部选择、讨伐选关、`< 关卡` 详情页、编队备战、无文字图标剧情跳过、战斗监测、胜利结算点「下一关」、章节星数宝箱红点自动领取、断线重连恢复。
  - **跳过已满三星关卡**：精准识别 `< 关卡` 与编队页的三星金星像素点亮状态（`3/3` 金星自动切下一关或下一小章，绝不重复耗体刷满星关，也绝不误点 `扫荡`）。
  - **按三星条件自动查队与换阵**：内置反编译核验的 **300 名角色属性索引**（元素/物魔攻/职业）；场上已有达标角色时**零点击直接开战**，缺人时自动按属性图标或「选别」弹窗筛选并替换场上最低等级角色（同时支持 `以 N 人完成关卡` 与 `队伍中有 <指定角色>`）。
  - **等级锁精准路由与终点章节停机**：基于 `StageAreaData` 核验（`第二部 1-1` 需 `Lv.40` 解锁），当 `第一部` 遇到 `Lv. ≤ 40` 等级锁时自动回溯 `第一部` 旧章节补满三星；`Lv. > 40` 受阻时自动切推 `第二部`；支持设定任意小章节（如 `第一部 3-6`）通关后自动停机。
- **双层钻石消费硬护栏（Fail-Closed，永久锁定开启）**：
  1. **整屏拦截层**：检测到 `确认消费钻石`、`购买体力`、`确认购买`、`是否花费` 等消费确认框立即安全停机；促销礼包弹窗仅允许点击安全关闭按钮。
  2. **落点复核与禁区层**：物理封锁顶部货币 `+` 购买栏（`0.26 ≤ x ≤ 0.80, y ≤ 0.10`），每次点击前二次复核落点邻域 OCR 文本，命中消费禁词即拒点停机并保存标注截图。
- **体力不足与体力药弹窗安全停机**：遇到 `体力不足` 或 `Global_MainUI_UseEnergy`（`使用道具` 恢复体力弹窗）立即安全停机（既不花钻，也不擅自吃药）。
- **原生 MAA v6.x 风格四标签页暗色桌面界面**：
  - **一键讨伐**：左栏可排序任务队列（运行蓝/完成绿/拦截红状态底色 + `⚙` 齿轮 + `完成后` 动作 + `开始/停止`），中栏动态任务设置（`常规设置 / 高级设置` + 底部章节解锁与安全提示），右栏实时 `1136×640` 标注缩略图与通俗中文日志流（支持 `📌 置顶` 与详细/简洁切换）。
  - **关卡与编队**：内置 **90 小章 / 537 关** 解锁等级与三星元素检索表（支持一键设为推图终点）+ **300 名角色** 属性速查表。
  - **小工具**：一键后台窗口只读识图诊断（`Probe`）+ 本地历史截图可视化离线回放（`Replay`）。
  - **设置**：MAA 分栏式连接设置、性能与调试截图开关、安全红线细则与核验说明。
- **网页版后台挂机优先 + PC 端兼容**：适配独立后台 Chrome 窗口（`--disable-backgrounding-occluded-windows`），`PrintWindow` 后台截图 + `PostMessage` 后台静默点击不抢鼠标。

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
python -m cherrytale_auto gui                                    # 启动 MAA v6 风格四标签页桌面 UI
python -m cherrytale_auto probe                                  # 扫描窗口 + 测试后台截图与 OCR（零点击）
python -m cherrytale_auto capture --label stage                  # 保存当前窗口截图与 OCR 文本到 local_captures/
python -m cherrytale_auto replay path/to/frame.png               # 离线回放任意截图，验证状态识别与护栏决策
python -m cherrytale_auto run --dry-run                          # 干跑模式（只识别不点击）
python -m cherrytale_auto run --target-area "第一部 3-6"          # 推进到第一部 3-6 通关后自动停机
python -m cherrytale_auto run --max-stages 10 --post-action beep # 最多推 10 关，结束后播放提示音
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
