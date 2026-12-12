# CherryTale Auto (`cherrytale-auto`)

> 《樱境物语 / Cherry Tale》本地视觉识图 + OCR + 状态机 **全日常一条龙 & 总关卡推进助手**。  
> 结合 **BAAS 风格 Fluent 桌面界面（PySide6 + PySide6-Fluent-Widgets）**、**MAA 系统通知与结构化战报** 以及 **竞技择弱 / 双轨扫荡机制**，主打 **纯本地界面交互、零协议伪造、硬编码钻石防误花护栏**。

---

## 核心特性

- **全日常「一条龙」可排序任务队列（反编译客户端全系统表交叉核验）**：
  - **体力与挂机补给**：`宴席` 每日两顿免费领体（默认 `0 钻` 单人开动，提供独立可选的 `一键邀请好友` 开关）、`锻炼草人` 一键领挂机经验、`辉煌航迹` 船舱 `搜集物资`、`荣耀之巅` 挂机宝珠。
  - **素材关卡日常（0 体力 · 0 扫荡券）**：支持自由勾选 7 类角色素材（`镇守 / 冲锋 / 精准 / 应援 / 轰炸 / 好感礼物 / 经验书`）并设定次数；可选 **「一键扫荡已三星关卡」** 或 **「打能打过的最高难度优先（未满三星自动看条件配队手打）」**。
  - **降临 · 遗迹日常**：支持自由组合六系 `物理 / 魔法` 共 12 类遗迹与次数，支持「已三星一键扫荡 / 最高难度配队手打」双模式；无扫荡券时默认安全跳过并记入战报（可切换为自动转手打）。
  - **竞技三大日常**：
    - `失控炼成阵`：可选 `一键组队（最高战力）` 或 `玩家自选阵容`，自动跳过战斗打满每日免费 5 次并领全服讨伐宝箱。
    - `竞技场` & `天命对决`：OCR 精确比对战力，**只挑比玩家战力低的最弱对手**；全高时自动刷新（含冷却等待），刷新达上限仍全高时默认采用最优收益策略**挑全场最低战力打完日常次数**（可切为保连胜跳过）；自动处理天命对决胜利翻牌与 10 秒挑战冷却。
  - **奖励一键领取**：`日常/周常任务与活跃宝箱`、`成就`、`信箱邮件`、`福利签到与在线奖励`、`每日免费特惠礼`、`好友收送礼`、`公会免费宾果签到 / 初级5000金币捐献（硬屏蔽中高级钻石捐献）/ 收挖矿`、`盛典/征途指引/冒险里程`。
- **渐进式级联「总关卡选择器」+ 全局模糊搜索（覆盖全部 7 大关卡体系 · 299 区域 1,569 关）**：
  - 涵盖 `主线讨伐`、`素材关卡（含元素试炼塔）`、`降临关卡（遗迹/水晶灵脉/英雄降临/封印挑战/地下城/当期活动）`、`挑战关卡（战术教学/修练之间/特别挑战/49角色体验）`、`辉煌航迹（初始/终极/六系属性试炼）`、`记忆档案馆（52往期复刻）`、`黑森林净化（24多波次区域）`。
  - **按需逐级展开（不堆砌下拉框）+ 顶部模糊搜索**（支持输入如 `火遗迹`、`镇守`、`4-6`、`桃乐丝`、`水晶` 一键定位回填）。
  - 支持 **「🌱 首次开图 / 开荒补星（三星优先 vs 推图优先，未满三星暂停/跳过）」** 与 **「🔁 后续日常刷取（扫荡 / 手打最高难度 × 自定义次数）」** 双模式智能切换，支持单关即跑或多关卡组合清单联跑。
- **MAA 式 Windows 原生系统通知 & 结构化详细战报**：
  - 任务完成、体力耗尽或触发三星暂停时，自动推送 **Windows 10/11 右下角系统通知（驻留系统通知中心 + 提示音）** 并弹出详细战报卡片，清晰分栏列出 **✅ 已完成事项清单**、**🎁 获得奖励汇总** 与 **⏭️ 未做/跳过/失败项的具体原因**，同步归档至 `logs/reports/`。

- **主线「讨伐」智能推进（客户端 Prefab + 412 张配置表交叉核验）**：
  - 全链路覆盖：登录/大厅唤醒、冒险入口、第一部/第二部选择、讨伐选关、`< 关卡` 详情页、编队备战、无文字图标剧情跳过、战斗监测、胜利结算点「下一关」、章节星数宝箱红点自动领取、断线重连恢复。
  - **跳过已满三星关卡**：精准识别 `< 关卡` 与编队页的三星金星像素点亮状态（`3/3` 金星自动切下一关或下一小章，绝不重复耗体刷满星关，也绝不误点 `扫荡`）。
  - **按三星条件自动查队与换阵**：内置反编译核验的 **300 名角色属性索引**（元素/物魔攻/职业）；场上已有达标角色时**零点击直接开战**，缺人时自动按属性图标或「选别」弹窗筛选并替换场上最低等级角色（同时支持 `以 N 人完成关卡` 与 `队伍中有 <指定角色>`）。
  - **等级锁精准路由与终点章节停机**：基于 `StageAreaData` 核验（`第二部 1-1` 需 `Lv.40` 解锁），当 `第一部` 遇到 `Lv. ≤ 40` 等级锁时自动回溯 `第一部` 旧章节补满三星；`Lv. > 40` 受阻时自动切推 `第二部`；支持设定任意小章节（如 `第一部 3-6`）通关后自动停机。
- **双层钻石消费硬护栏（Fail-Closed，永久锁定开启）**：
  1. **整屏拦截层**：检测到 `确认消费钻石`、`购买体力`、`确认购买`、`是否花费` 等消费确认框立即安全停机；促销礼包弹窗仅允许点击安全关闭按钮。
  2. **落点复核与禁区层**：物理封锁顶部货币 `+` 购买栏（`0.26 ≤ x ≤ 0.80, y ≤ 0.10`），每次点击前二次复核落点邻域 OCR 文本，命中消费禁词即拒点停机并保存标注截图。
- **体力不足与体力药弹窗安全停机**：遇到 `体力不足` 或 `Global_MainUI_UseEnergy`（`使用道具` 恢复体力弹窗）立即安全停机（既不花钻，也不擅自吃药）。
- **BAAS 风格 Fluent 桌面界面（PySide6-Fluent-Widgets，白 / 黑 / 跟随系统）**：
  - **主页三栏（MAA 式）**：左栏任务卡片（勾选、拖动排序、完成后动作、开始 / 只读演练）；中栏是选中任务的设置，全部是可展开卡片；右栏是状态横幅（可展开实时画面，默认收起）、通关 / 跳过满星 / 战败 / 护栏拦截四个数字和运行日志（「动作」「含识别详情」两档）。
  - **预设放在标题栏标签**：日常一条龙 / 仅推主线讨伐 / 自定义关卡刷取，可另存自己的预设。
  - **其他页**：关卡（总关卡选择与刷取队列）、战报（历次运行的战报）、工具（窗口诊断与离线回放、讨伐章节索引、全角色属性表）、设置。
  - 运行中任务和设置锁定，只能停止；窗口大小可调并记住。
- **网页版后台挂机优先 + PC 端兼容**：适配独立后台 Chrome 窗口（`--disable-backgrounding-occluded-windows`），`PrintWindow` 后台截图 + `PostMessage` 后台静默点击不抢鼠标。

---

## 快速开始

### 直接用打包版（不用装 Python）
下载 `樱境物语自动化_<版本>_<提交>.zip`，解压到任意文件夹，双击 `樱境物语自动化.exe`。
第一次用：设置 → 游戏窗口与点击方式 → 「打开专用游戏窗口」，在里面登录进入游戏，回主页勾任务点开始。
包里的 `使用说明.txt` 讲了文件放在哪、怎么更新、出问题怎么导出问题包。

### 从源码运行

#### 环境要求
- Windows 10 / 11
- Python 3.11+
- 依赖包：`numpy`、`opencv-python`、`pillow`、`pydantic`、`PySide6-Essentials`、`pywin32`、`rapidocr-onnxruntime`

```powershell
pip install -e .
```

#### 1. 先做窗口连通诊断（推荐首次运行）
先打开你的游戏窗口（推荐「游戏专用Chrome」独立窗口，不最小化），然后执行只读诊断：

```powershell
# 扫描可用窗口、测试后台截图并做一次 OCR（不会点击游戏）
python -m cherrytale_auto probe
```

确认能清晰抓到游戏画面和中文 OCR 后，再试一次干跑（只识别与决策，不发点击）：

```powershell
python -m cherrytale_auto run --dry-run --max-ticks 10
```

#### 2. 启动桌面界面
双击仓库根目录的 `Start-CherryTaleAuto.cmd`，或命令行运行：

```powershell
python -m cherrytale_auto gui
```

#### 3. 常用 CLI 命令
```powershell
python -m cherrytale_auto gui                                    # 启动桌面界面
python -m cherrytale_auto probe                                  # 扫描窗口 + 测试后台截图与 OCR（零点击）
python -m cherrytale_auto selftest --out r.json                  # 只读自检：路径、规则、识字模型、窗口、界面，结果写进文件
python -m cherrytale_auto capture --label stage                  # 保存当前窗口截图与 OCR 文本到 local_captures/
python -m cherrytale_auto replay path/to/frame.png               # 离线回放任意截图，验证状态识别与护栏决策
python -m cherrytale_auto run --dry-run                          # 干跑模式（只识别不点击）
python -m cherrytale_auto run --target-area "第一部 3-6"          # 推进到第一部 3-6 通关后自动停机
python -m cherrytale_auto run --max-stages 10 --post-action beep # 最多推 10 关，结束后播放提示音
```

### 文件放在哪
- 规则和关卡表：程序文件夹的 `configs/`（源码运行时就是仓库的 `configs/`）。
- 日志 `logs/`、截图 `local_captures/`、设置 `configs/user_settings.local.json`、问题包 `问题包/`、专用 Chrome 资料 `GameChrome/`：放在**数据文件夹**。
  源码运行时数据文件夹是仓库根目录；打包版是 exe 所在文件夹，那里不能写时改用 `%LOCALAPPDATA%\CherryTaleAuto`。
  环境变量 `CHERRYTALE_DATA_DIR` 可以指定别的位置。设置页「关于」里写着实际位置。

### 出了问题
主页右下「导出问题包」：最近 3 次运行的日志、战报、停机截图（可不带）、设置、屏幕和游戏窗口信息打成一个 zip（最大 30 MB）。
日志里的用户文件夹路径会替换掉；只记录标题含「樱境」的窗口，其他窗口只记个数。

### 打包（维护者）
在 Windows 上用单独的打包环境（只装 `PySide6-Essentials`，Fluent 组件 `--no-deps`，见 `packaging/requirements-build.txt`）：

```powershell
python -m venv E:\projects\cherrytale-auto-build\venv
E:\projects\cherrytale-auto-build\venv\Scripts\python.exe -m pip install -r packaging\requirements-build.txt
E:\projects\cherrytale-auto-build\venv\Scripts\python.exe -m pip install --no-deps PySide6-Fluent-Widgets==1.11.3
E:\projects\cherrytale-auto-build\venv\Scripts\python.exe packaging\build.py
```

`build.py` 只打包已提交的代码（`git archive HEAD`），产物和 SHA-256 在 `E:\projects\output\樱境物语自动化\`。
打完包解压到新文件夹，跑 `樱境物语自动化.exe selftest --out r.json` 检查。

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

## 许可证

本项目以 **GNU GPL v3** 发布（见 `LICENSE`）。界面用到的 PySide6-Fluent-Widgets 是 GPLv3，所以整个项目随之改为 GPLv3（此前为 MIT）。

---

## 免责声明与版权说明

- 本仓库**仅包含原创自动化工具源代码、脱敏规则配置与文档**，不包含、不分发任何游戏本体、解包素材、音频、配置表或反编译代码。
- 本工具仅基于本地屏幕图像识别与标准窗口输入事件辅助个人单人主线推图，不修改游戏内存、不伪造网络协议、不绕过任何认证或人机校验。
- 自动化操作仍可能违反游戏服务条款并存在封号风险，请在个人账号上审慎使用并自行承担后果；内置钻石护栏用于降低误点风险，但不构成绝对担保。
