# 游戏主线「讨伐」Prefab 反编译与真机画面核验记录

> 本文件仅记录从本地客户端与热更 Bundle 的 UI Prefab 节点树、RectTransform 坐标及简体中文本地化表核验得出的**结构结论与自动化规则依据**，不包含、不分发任何游戏原始二进制资源或版权素材。

## 1. 核验来源与方法

1. **本地 Unity 客户端与元数据**：
   - `CherryTale_Data/il2cpp_data/Metadata/global-metadata.dat`（IL2CPP v27 类型、字段与 UI 视图方法表）
   - `CherryTale_Data/resources.assets`（内置核心 UI Prefab：`Level_return_Main_new`、`Level_LevelClass_close`、`Story_PerfromUI`、`BattleResult_Main`、`BattleFail_Main` 等）
   - `LocalLow/SuperHGame/CherryTale/Patch/LanguageSettings_zhcn.txt`（简体中文键值对本地化表，含全部 16 条 `星等条件` 模板）
   - 热更 UI Prefab AssetBundle（内存解混淆后由 `UnityPy` 解析 `RectTransform` 层级与 `1136×640` 标准画布坐标：`Fight_team_Anime`、`Role0_team`、`Role0_team_Filter`、`Role2DHUD`、`Global_NoneStackUI_All`、`Global_TextDialog`、`Global_MainUI_UseEnergy`、`Global_CongratulationGet_Frame`、`Global_TeachSkip`）
2. **网页端真机窗口实测（`游戏专用Chrome`）**：
   - 外层窗口客户区 `1920×1032`，内嵌居中 `1136×640`（16:9）Unity WebGL 画布 `Rect(388, 272, 1524, 912)`。
   - `PrintWindow(PW_RENDERFULLCONTENT)` 后台截屏（约 28ms）与 `Chrome_RenderWidgetHostHWND` `PostMessage` 后台静默点击均已实测生效。
3. **社区开源项目交叉对照（仅取经设计与核验数据真相，零协议发包、零第三方代码拷贝）**：
   - `Cherrytale-Tool-One`：完整交叉核对主线 90 小章 / 537 关结构、星等条件映射、星数宝箱槽位、目标关卡停止及消费失败即停（Fail-Closed）原则；所有数值均以本地 `resources.assets` 反编译表为准独立生成，**不采用任何协议发包逻辑，不复用任何 GPL 代码**。
   - `MaaAssistantArknights`（MAA）：参考声明式 `ocr_replace` 文本纠偏设计，以及 MAA v6.x `RootView` / `TaskQueueView` / `FightTaskUserControl` / `SettingsView` 四标签页 + 三栏任务队列暗色桌面 UI 交互范式。
   - `blue_archive_auto_script`（BAAS）：参考 `core/picture.py` 的 `deal_with_pop_ups` 过渡庆祝弹层安全空白点击消解、`co_detect` 同帧短时防重复点击消抖、`task_utils.py:to_region` 地图当前章节号实时读取导航、已满三星小章运行期记忆免重进，以及 `explore_task.py` 灵活章节列表/区间队列（如 `1-2..3-6, 4-5`）。

---

## 2. 核心反编译发现（纠正直觉假设的关键差异）

在反编译真实 UI Prefab 后，确认以下 **8 处与常规直觉完全不同** 的界面真相：

1. **冒险地图（`Level_Top_OB`）上的「挑战关卡」不是开战按钮，而是独立的战术教学模式**：
   - 冒险地图四角分别为：左 `讨伐`（主线）、上 `挑战关卡`（战术教学）、下 `素材关卡`、右 `辉煌航迹`。
   - 若将 `挑战关卡` 误配为开战按钮，脚本会在冒险页误入战术教学，再点左上角 `< 挑战关卡` 返回冒险页形成死循环。
   - **修正**：彻底从开战词表移除 `挑战关卡` / `挑战`；并新增 `WRONG_SUBPAGE` 自动纠偏——若左上角返回栏（`norm_x ≤ 0.26, norm_y ≤ 0.12`）出现 `挑战关卡` / `素材关卡` / `辉煌航迹` 等非讨伐页标题，自动点击左上角返回冒险页。
2. **全局顶栏（`Global_NoneStackUI_All`）的左上角返回区与顶部货币加号禁区**：
   - 所有二级页面左上角 `ReturnBtn_Root` 均显示 `< [当前页名]`（如 `< 冒险`、`< 讨伐`、`< 挑战关卡`）。正向寻路按钮查找**默认屏蔽左上角返回区**（`norm_x ≤ 0.26, norm_y ≤ 0.12`），彻底杜绝在讨伐页误点 `< 讨伐` 退回上一页。
   - 顶部居中 `currency_plane`（`0.26 ≤ norm_x ≤ 0.80, norm_y ≤ 0.10`）包含钻石、金币、体力的 `+` 购买入口（`Diamond_Btn` / `Money_Btn` / `EnergyAdd_Btn`），已在 `DiamondSafetyGuard` 中设为**硬坐标禁区**，物理禁止任何落点落入该区域。
3. **编队备战页（`Role0_team` + `Fight_team_Anime`）的实际开战文案是「战斗开始」**：
   - `Fight_team_Anime/Fight_team/PVE_Btn/StartText` 简体中文实为 **`战斗开始`**（右下角 `norm ≈ (0.85, 0.86)`），左侧配有 `OneTouch_Btn`（**`一键组队`**）。
4. **讨伐选关页（`Level_return_Main_new`）存在两处不同的 `New` 标签与付费/礼包陷阱**：
   - 左上角下方 `EleBtn/Btn_VoyageGift` 为 **`启程献礼`**（`norm=(0.116, 0.349)`）→ 已加入 `forbidden_click_keywords` 禁点。
   - 偏中右 `Info/Left/StoryBox`（HCG 故事盒）自带 `NewTip`（**`norm_x = 0.749`**）与 `Unlock_Btn`（`解锁`，`norm_x = 0.699`），而右侧真正可进图的关卡列表 `Section/LevelView` 中关卡卡片的 `New` 标签位于 **`norm_x = 0.809`**，可点击行中心在 **`norm_x = 0.85`**，右侧星数宝箱 `Box/Gold` 在 `norm_x = 0.941`。
   - 此外，`TagArrow/Arrow/Text`（`点击进入关卡`）在 Prefab 中默认 `active=False`（仅新手引导激活），左下角 `Info/down/Botton_NewsSection` 提供 **`最新进度`** 按钮（`norm=(0.127, 0.891)`），未开放关卡显示 `Unopened/OpenLevel_Text`（`Lv.XX`）。
   - **修正**：关卡 `New` 识别严格限定在 `0.780 ≤ norm_x ≤ 0.865`，点击落点固定在 `norm_x = 0.85`（避开左侧 `StoryBox` 与右侧宝箱预览）；无 `New` 时先点一次 `最新进度` 跳转前沿小章，再选取 `Lv.XX` 锁线上方最靠下的已解锁关卡。
5. **剧情界面（`Story_PerfromUI`）的跳过按钮是纯图标，且常规主线对话会动态隐藏 `Title_Story (OFF/ON)`**：
   - `Story_PerfromUI/BackGround_FullScreen/BtnGroup` 位于对话框右上方（**底部偏上 `cy = 511, norm_y = 0.798`**，而非屏幕右上角！），采用 `MiddleRight` 的 `HorizontalLayoutGroup`（`spacing = 10`）：依次排列 `Title_Story(130, 仅 HCG 动态模式激活，主线对话运行时隐藏！)` → `Root_word(45)` → `Root_Auto(45)` → `Root_Close(45)` → **`Root_Skip/SkipBtn(45, 绿色双三角 ⏩ 纯图标，恒在右起第 2 个，norm_x = 0.921)`** → `Root_info(45, 右起第 1 个紫红菜单图标)`。
   - **真机主线对话核验**：普通主线剧情画面整屏仅 1 行对白字幕，无 `跳过` 文字也无 `OFF/ON` 文字；现由 `extract_story_skip_button` 直接检测 `norm_x ∈ [0.885, 0.955], norm_y ∈ [0.755, 0.855]` 的绿色 `⏩` 图标质心，并校验同行等距（`pitch ≈ 0.0484 * cw`）的 **5 枚白色圆环按钮边框**（半径 `0.0080..0.0138 * cw` 白色像素占比 `≥ 0.35` 命中至少 4 枚），在主线对话真机图 100% 命中，61 张历史非剧情截图 **0 误报**。
   - 点击 `SkipBtn` 后若弹出确认框（如 `观看剧情` + `确认`、`跳过整段教学` + `确认` 或 `要观看战斗展演吗？` + `略过展演`）则自动点击对应跳过确认键；教学跳过 `Global_TeachSkip` 右上角按钮文案则为英文 **`SKIP`**。
6. **战斗结算（`BattleResult_Main` / `BattleFail_Main`）的小章末关「章节完成」文案与纯图标底栏圆钮**：
   - `BattleResult_Main`（胜利）：真实 Text 组件为 **`获得经验`**、**`获得道具`**，右下角黄色主按钮 `Btn_Next/Text` 在小章中间关（`关卡1..5`）显示 **`下一关`**，而在小章末关（`关卡6`，或 `1-1` 的 `关卡3`）切换为 **`章节完成`**（`egametext.uiphrase.stage.section_complete`）；左侧 3 枚圆钮 `Btn_Replay (↻)` / `Btn_Leave (🚪→)` / `Btn_info (📊)` 的子文字节点 `RedoText` / `LeaveText` / `InfoText` 在 Prefab 中均为 `m_IsActive=False`（纯图标）。
   - `BattleFail_Main`（战败）：真实 Text 组件为养成跳转提示（**`召唤更多英雄`**，`egametext.uiphrase.stage.summon`），右下角 3 枚圆钮同样为纯图标（重试圆钮 `Btn_Replay` 位于 `norm=(0.874, 0.936)`），无文字时自动按 Prefab 归一化坐标点击重试。
   - **体力药水弹窗（`Global_MainUI_UseEnergy`）**：当背包有体力药水但当前体力不足以开战时，弹窗标题为 **`使用道具`**（含列表按钮 **`使用`** 与底部 **`关闭`**），而非直接写“体力不足”——现已纳入 `DiamondSafetyGuard` 第一层，一旦检出立即按 `STAMINA_EXHAUSTED` 安全停机。
7. **点击讨伐关卡行后先进入中间详情页（`Level_LevelClass_close`，左上 `< 关卡`），而非直接进编队**：
   - 在 `Level_return_Main_new`（`< 讨伐`）点击关卡卡片后，首先打开的是 `Level_LevelClass_close`（左上 `< 关卡`）：
     - 右下角进编队按钮 `Ready_Btn` 文案为 **`战斗准备`**（`norm=(0.879, 0.807)`），而非 `战斗开始`；当冒险团等级不足时该按钮隐藏并显示 **`关卡未解锁 需冒险团达到XX级`**。
     - 左右边缘配有同一小章内快速切关箭头 `PreArea_btn`（`<`，`norm=(0.029, 0.492)`）与 `NextArea_btn`（`>`，`norm=(0.988, 0.492)`）。
   - **三星点亮像素核验**：`星等条件` 下方 3 行条件左侧星标（`[row.left - 0.026*cw : row.left - 0.004*cw]`）在真机 WebGL 截图中，**已达成金星**满足 `(R>185) & (G>135) & (R-B>75)` 的像素占比达 **`0.521..0.644`**，**未达成灰星**占比恒为 **`0.000`**（阈值设为 `0.10` 余量极宽）。若 3 颗星全亮则自动点右侧 `>` 跳往下一关（绝不重复耗体刷满星关），小章全满星则退回 `< 讨伐` 切换下一小章圆标（`y=0.953, x=0.207 + idx*0.053`）；若遇等级锁，在 `auto` 选部模式下会自动从受限的 `第一部` 切换至 `第二部` 或回退上一章节（`x=0.025, y=0.391 / 0.297`）查漏补星。
8. **按未达成三星条件自动核对与调整编队（`Fight_team_Anime` + `Role0_team_Filter` + `Role2DHUD`）**：
   - `LanguageSettings_zhcn.txt` 中队伍类 `星等条件` 共涵盖 6 种属性（`火/土/风/水/光/暗 系`）、2 种攻击类型（`物攻/魔攻`）与 7 种定位（映射至 `Role0_team_Filter` 的 `前排强袭攻击 / 防护 / 狙击 / 毁灭 / 辅助`）。
   - `Fight_team_Anime` 右栏自带 6 枚一键属性筛选开关 `Select_battleelement`（位于 `选别/等级/降序` 栏下方 `+0.067*h`、`norm_y=0.323`，X 坐标依次为 `火=0.706, 土=0.754, 风=0.803, 水=0.851, 光=0.900, 暗=0.947`）以及 `Select_Btn`（**`选别`**，`norm=(0.732, 0.256)`，打开 `Role0_team_Filter` `筛选 -> 重置 -> 勾选条件 -> 确定`）。
   - **“已有则不换”核验依据**：反编译 `Hero_ListCopy` 确认已上阵角色卡片覆盖半透明暗遮罩 `Image_dark`（`m_Color = rgba(34, 22, 22, 0.522)`），数学上将卡片底板亮度上限压至 `≤ 135.4`（未上阵浅米色底板 80 分位亮度 `> 175`）。筛选出目标属性/类型后：
     - 若检测到任一卡片已带 `Image_dark` 暗遮罩（或角色名已出现在左侧场上 `Role2DHUD`），说明**当前队伍已满足该条件，直接保持原队点击 `战斗开始`**；
     - 若均未上阵且场上已满 5 人（识别左侧场上 `Lv.XX` 数量），先点击等级最低角色的 `Role2DHUD/Role_Btn`（`Lv.XX` 下方 `+0.13*h`）腾出 1 个位置，再点击右侧列表第 1 位高战力达标角色上阵，随后开战。
9. **全量配置表（`resources.assets` 412 张 `TextAsset`）反编译核验结论**：
   - **90 小章 / 537 关与第二部 `Lv.40` 解锁阈值（`StageAreaData` + `StageSectionData`）**：
     - 现役主线讨伐共 **90 个小章节、537 个关卡**（`第一部` 10 大章 60 小章 357 关，`1-1` 含 3 关、其余每小章 6 关；`第二部` 5 大章 30 小章 180 关，每小章 6 关），已提取纯结构索引至 `configs/crusade_stage_index.json`。
     - **关键等级锁真相**：`第一部` `1-1..3-6` `unlockLV = 1`，`4-1..4-6` `unlockLV = 22..27`，`5-1 = 28`，`6-1 = 34`，`7-1 = 40`，`8-1..10-6 = 50`；而 **`第二部` `1-1「通道」` 的 `unlockLV = 40`**（`1-2..1-6 = 41..45`，`2-1..5-6 = 45..50`）。
     - **路由修正**：当玩家在 `第一部` 遇到 `Lv. ≤ 40` 的等级锁（例如卡在 `4-1` 需 `Lv.22`）时，说明玩家等级必 `< 40`，`第二部` 100% 处于未解锁状态；状态机**不再盲目切往第二部白跑一趟**，而是直接在 `第一部` 点击左侧上一大章圆标（`x=0.025, y=0.391 / 0.297`）回溯查漏补满未三星关卡。仅当 `第一部` 卡在 `Lv. > 40`（如 `8-1` 需 `Lv.50`）时，才自动切往 `第二部` 推进 `Lv.40..49` 区间章节。
   - **300 名角色属性速查与全类型 `StageStarConditionData` 支持**：
     - 从 `RoleInfoData` + `ElementData` + `JobData` + `LanguageSettings_zhcn.txt` 提取全部 **300 名角色**的简体中文名、元素（`火/水/风/土/光/暗/无`）、攻击类型（`物攻/魔攻`）与职业（`镇守/冲锋/精准/应援/轰炸`）至 `configs/hero_attributes_zhcn.json`。
     - 在出战准备页，若左侧场上 `Role2DHUD` 已识别出满足三星条件的角色名，**零点击直接点 `战斗开始`**，无需额外点开筛选栏；同时完整覆盖 `StageStarConditionData` 中的 `conditionType=3/4/5`（元素/攻型/职业）、`conditionType=6`（`以 1..4 人完成关卡`，自动下阵多余角色至目标人数）、`conditionType=12/21..26`（指定属性终结/追击）及 `conditionType=40`（`队伍中有 <指定角色名>`）。
   - **章节星数宝箱红点防误触（`Setp1..3_Chest/Chest_open_all/RedDot`）**：
     - 真机画面中 `< 讨伐` 右下角 3 档星数宝箱（`norm_y = 0.831, norm_x = 0.278 / 0.335 / 0.388`）里的第 3 档 `18★` 宝箱**自带红色箱盖贴图**（若检测箱体红色会无限误点未解锁宝箱）。
     - 反编译 `Level_return_Main_new` Prefab 确认真正的 `RedDot` 锚定在箱体右上外侧 `(+24.9, +18.6)`（即 `norm_y = 0.802, norm_x = 0.300 / 0.356 / 0.410`），落在中性浅灰底板上（未可领时红色像素占比恒为 `0.000`），仅在检出真实 `RedDot` 时才点击对应宝箱领取奖励。

---

## 3. 已核验 Prefab 与状态机映射总表

| 状态 (`ScreenState`) | 反编译 Prefab / 节点路径 | 核验识别特征（1136×640 归一化坐标） | 执行动作与安全边界 |
|---|---|---|---|
| `ADVENTURE_ENTRY` | 主城 Lobby | `冒险`（右下 `0.94, 0.97`），伴随 `总战力`/`征途任务`/`在线奖励` | 点击 `冒险`；主城常驻 `特惠礼包` 图标不触发弹窗误报，但仍在禁点名单中 |
| `CRUSADE_ENTRY` | `Level_Top_OB` | `讨伐`（左 `0.22, 0.53`），屏蔽左上 `< 冒险` | 仅点击 `讨伐`，绝不点 `挑战关卡` / `素材关卡` / `辉煌航迹` |
| `CRUSADE_PART_SELECT` | `Level_Main_Select` | `第一部`（`0.33, 0.21`）/ `第二部`（`0.67, 0.21`）+ 底栏 `点击任一空白处关闭` | 默认 `auto` 优先选未满 `100%` 的 `第一部`（或按 GUI 指定的 `part1`/`part2`），点击 `StoryCg` 卡片中心；同时通过 `x≥0.18` 排除 `Level_return_Main_new` 左缘 `x=0.043` 的部数切换下拉框 |
| `WRONG_SUBPAGE` | `Global_NoneStackUI_All/Main/Return_copy` | 左上返回区（`x≤0.26, y≤0.12`）命中 `挑战关卡` / `素材关卡` / `辉煌航迹` 等 | 点击左上角返回按钮退回 `冒险` 页 |
| `CRUSADE_MAP` | `Level_return_Main_new` | 左上 `< 讨伐` 或屏内含 `最新进度` / `每日限量` / `点击进入关卡` | ① 等级锁（`解锁条件`/`冒险团达到`/`Lv.XX` 锁首行）自动切 `第二部` 或回退上一章 → ② `点击进入关卡` / 右栏 `New` / 未首通 `x50` → ③ 点一次 `最新进度` → ④ 进入已解锁关卡核对三星 |
| `STAGE_DETAIL` | `Level_LevelClass_close` | 左上 `< 关卡`、右下 **`战斗准备`**（`0.879, 0.807`）或 `关卡未解锁` | ① `关卡未解锁` 退回讨伐页；② `3/3` 金星（`gold_ratio ≥ 0.10`）点右侧 `>`（`0.985, 0.492`）跳过不重打；③ `<3` 星提取待达成条件并点 **`战斗准备`**（绝不点 `扫荡`/`扫荡五次`） |
| `STAGE_PREP` | `Role0_team` + `Fight_team_Anime` | 右下 `PVE_Btn/StartText` = **`战斗开始`**（兼容 `开始战斗`） | ① 若由 `下一关` 直入且 `3/3` 星则退回；② 按未达成三星条件点属性图标或 `选别` 核对队伍（已有对应角色则不换，缺人则下阵最低 `Lv.XX` 换上首位达标角色）；③ 点击 `战斗开始`（空队保护自动点 `一键组队`） |
| `TEAM_FILTER` | `Role0_team_Filter` | 弹窗同时含 `筛选` + `重置` + `确定` | 依次点击 `重置` → 勾选三星条件所需 `物攻/魔攻/职业` → 点击 `确定` 返回编队 |
| `STORY_SKIP` | `Story_PerfromUI`, `Global_TeachSkip`, `Global_TextDialog` | ① `观看剧情` + `确认` 弹窗；② `SKIP` / `跳过` 文本；③ 底栏 `OFF`/`ON`（`y≈0.80`）锚点 | 点击 `确认` / `SKIP` / 由 `OFF`/`ON` 偏移计算的 `SkipBtn` 图标（全程经钻石护栏复核） |
| `BATTLE_ACTIVE` | `Battle_Main` + `BattleHeroBtn_Root` | 左上 `Stage 1..9`、左下 `Auto`、或 `追击技能`/`中断技能`/`敌方吟唱中`/`自动战斗中无法操作` | 保持等待（战斗专属超时 ≥180s），可选点 `跳过该场次战斗` |
| `BATTLE_VICTORY` | `BattleResult_Main` | `获得经验` / `获得道具` / `下一关` / `自动进入下一关` | 通关计数 +1，优先点 `下一关`；小章末尾无 `下一关` 时点 `EXIT` 回选关页续推新章 |
| `BATTLE_DEFEAT` | `BattleFail_Main` | `失败了` / `召唤更多角色` 或底栏 `Redo`+`EXIT`（无胜利文本） | 连续战败计数 +1；未达上限点 `Redo` 重试，达上限立即 `DEFEAT_LIMIT` 停机 |
| `REWARD_OR_CONTINUE` | `Global_CongratulationGet_Frame`, `Global_VipUP_Frame`, 达成成就 / 章节里程碑弹层 | `Congratulations` (`congrat`/`ulations`) / `达成成就` / `完成主线章节` / `免费纳入囊中` / `恭喜获得` / `提升至` / `请点击任一处`（过滤全服跑马灯且整屏无消费禁词） | 有框按钮（`确定`/`确认`/`继续`）点按钮中心；无框任意点击弹层一律点击 `Img_Click_toClose` 热区内兼遮罩背景锚点 `(0.50, 0.88)` / `(0.06, 0.50)`（规避底缘 `norm_y≈0.97` 文字落在 `[0.09..0.91]` 热区外不生效的问题） |
| `DISCONNECT_MODAL` (`WEBGL_CRASH`) | 浏览器原生 `alert()`（位于 `1136×640` 画布上方 EROLABS 黑栏区） | `Out of memory` / `WebGL build` 白色原生弹窗检测（`< 0.1ms` 采样触发局部 OCR） | **立即安全停机**并提示点击浏览器「确定」+ `F5` 刷新（或切换绑定本地 PC 客户端规避浏览器单标签页内存上限） |
| `STAMINA_EXHAUSTED` | `Global_MainUI_UseEnergy`, `Global_TextDialog` | `体力不足` / `购买体力` / `尚有体力药水还没使用` 或 `使用道具`+`使用`+`关闭` | **立即安全停机**（不花钻石、不自动喝药） |
| `SPEND_MODAL_BLOCKED` | `Global_TextDialog` (`Btn_diamond`), 礼包/商城页 | `确认消费钻石` / `购买10个` / `以钻石购买` / `是否花费` / 顶部货币加号栏禁区 | **双层硬拦截并立即停机**，保存标注现场截图至 `local_captures/` |
