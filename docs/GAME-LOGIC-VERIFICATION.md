# 游戏主线「讨伐」Prefab 反编译与真机画面核验记录

> 本文件仅记录从本地客户端与热更 Bundle 的 UI Prefab 节点树、RectTransform 坐标及简体中文本地化表核验得出的**结构结论与自动化规则依据**，不包含、不分发任何游戏原始二进制资源或版权素材。

## 1. 核验来源与方法

1. **本地 Unity 客户端与元数据**：
   - `CherryTale_Data/il2cpp_data/Metadata/global-metadata.dat`（IL2CPP v27 类型、字段与 UI 视图方法表）
   - `CherryTale_Data/resources.assets`（内置核心 UI Prefab：`Level_return_Main_new`、`Story_PerfromUI`、`BattleResult_Main`、`BattleFail_Main` 等）
   - `LocalLow/SuperHGame/CherryTale/Patch/LanguageSettings_zhcn.txt`（简体中文键值对本地化表）
   - 热更 UI Prefab AssetBundle（内存解混淆后由 `UnityPy` 解析 `RectTransform` 层级与 `1136×640` 标准画布坐标：`Fight_team_Anime`、`Role0_team`、`Global_NoneStackUI_All`、`Global_TextDialog`、`Global_MainUI_UseEnergy`、`Global_CongratulationGet_Frame`、`Global_TeachSkip`）
2. **网页端真机窗口实测（`游戏专用Chrome`）**：
   - 外层窗口客户区 `1920×1032`，内嵌居中 `1136×640`（16:9）Unity WebGL 画布 `Rect(388, 272, 1524, 912)`。
   - `PrintWindow(PW_RENDERFULLCONTENT)` 后台截屏（约 28ms）与 `Chrome_RenderWidgetHostHWND` `PostMessage` 后台静默点击均已实测生效。
3. **社区开源项目交叉对照**：
   - `Cherrytale-Tool-One`：仅对照主线章节/小章（Area 每章 6 关，1-1 为 3 关）、默认编队槽位与体力耗尽停止边界；**不采用任何协议发包逻辑，不复用任何 GPL 代码**。

---

## 2. 核心反编译发现（纠正直觉假设的关键差异）

在反编译真实 UI Prefab 后，确认以下 **6 处与常规直觉完全不同** 的界面真相：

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
5. **剧情界面（`Story_PerfromUI`）的跳过按钮是纯图标，无「跳过」文字**：
   - `Story_PerfromUI/BackGround_FullScreen/BtnGroup` 位于对话框右上方（**底部偏上 `cy = 511, norm_y = 0.798`**，而非屏幕右上角！），采用 `MiddleRight` 的 `HorizontalLayoutGroup`（`spacing = 10`）：依次排列 `Title_Story(130, 含 OFF/ON 文本)` → `Root_word(45)` → `Root_Auto(45)` → `Root_Close(45)` → **`Root_Skip/SkipBtn(45, 纯图标)`** → `Root_info(45)`。
   - 因为 `Root_info` 在 `Root_Skip` 右侧，从 OCR 识别到的 `OFF` / `ON` 文本框中心到 `SkipBtn` 中心的水平偏移量恒定不变（`OFF` 向右 `+0.206 * 画布宽`，`ON` 向右 `+0.231 * 画布宽`，`Y` 相同）。
   - 点击 `SkipBtn` 后弹出 `Global_TextDialog` / `Global_TextDialogWithToggle`，固定三键为 `取消` | **`观看剧情`** | **`确认`**；教学跳过 `Global_TeachSkip` 右上角按钮文案则为英文 **`SKIP`**。
6. **战斗结算（`BattleResult_Main` / `BattleFail_Main`）的「胜利 / 失败」是美术图片而非 Text 组件**：
   - `BattleResult_Main`（胜利）：真实 Text 组件为 **`获得经验`**、**`获得道具`**、底部 **`下一关`**（`Btn_Next/Text`）及 **`STATS`** / **`Redo`** / **`EXIT`**（或倒计时 `自动进入下一关` / `X秒后返回至组队画面`）。
   - `BattleFail_Main`（战败）：真实 Text 组件为养成跳转提示（如 **`召唤更多角色`**）及底部 **`STATS`** / **`Redo`**（`Btn_Replay`）/ **`EXIT`**（`Btn_Leave`），且不含 `获得经验` / `获得道具` / `下一关`。
   - **体力药水弹窗（`Global_MainUI_UseEnergy`）**：当背包有体力药水但当前体力不足以开战时，弹窗标题为 **`使用道具`**（含列表按钮 **`使用`** 与底部 **`关闭`**），而非直接写“体力不足”——现已纳入 `DiamondSafetyGuard` 第一层，一旦检出立即按 `STAMINA_EXHAUSTED` 安全停机。

---

## 3. 已核验 Prefab 与状态机映射总表

| 状态 (`ScreenState`) | 反编译 Prefab / 节点路径 | 核验识别特征（1136×640 归一化坐标） | 执行动作与安全边界 |
|---|---|---|---|
| `ADVENTURE_ENTRY` | 主城 Lobby | `冒险`（右下 `0.94, 0.97`），伴随 `总战力`/`征途任务`/`在线奖励` | 点击 `冒险`；主城常驻 `特惠礼包` 图标不触发弹窗误报，但仍在禁点名单中 |
| `CRUSADE_ENTRY` | `Level_Top_OB` | `讨伐`（左 `0.22, 0.53`），屏蔽左上 `< 冒险` | 仅点击 `讨伐`，绝不点 `挑战关卡` / `素材关卡` / `辉煌航迹` |
| `CRUSADE_PART_SELECT` | `Level_Main_Select` | `第一部`（`0.33, 0.21`）/ `第二部`（`0.67, 0.21`）+ 底栏 `点击任一空白处关闭` | 默认 `auto` 优先选未满 `100%` 的 `第一部`（或按 GUI 指定的 `part1`/`part2`），点击 `StoryCg` 卡片中心；同时通过 `x≥0.18` 排除 `Level_return_Main_new` 左缘 `x=0.043` 的部数切换下拉框 |
| `WRONG_SUBPAGE` | `Global_NoneStackUI_All/Main/Return_copy` | 左上返回区（`x≤0.26, y≤0.12`）命中 `挑战关卡` / `素材关卡` / `辉煌航迹` 等 | 点击左上角返回按钮退回 `冒险` 页 |
| `CRUSADE_MAP` | `Level_return_Main_new` | 左上 `< 讨伐` 或屏内含 `最新进度` / `每日限量` / `点击进入关卡` | ① `点击进入关卡` → ② 右栏 `0.78..0.865` 的关卡 `New` → ③ 点一次 `最新进度` → ④ 选 `Lv.XX` 上方最末解锁关（落点 `x=0.85`） |
| `STAGE_PREP` | `Role0_team` + `Fight_team_Anime` | 右下 `PVE_Btn/StartText` = **`战斗开始`**（兼容 `开始战斗`） | 点击 `战斗开始`；若连续 2 次画面未变且存在 `一键组队`（空队保护），自动点一次 `一键组队` |
| `STORY_SKIP` | `Story_PerfromUI`, `Global_TeachSkip`, `Global_TextDialog` | ① `观看剧情` + `确认` 弹窗；② `SKIP` / `跳过` 文本；③ 底栏 `OFF`/`ON`（`y≈0.80`）锚点 | 点击 `确认` / `SKIP` / 由 `OFF`/`ON` 偏移计算的 `SkipBtn` 图标（全程经钻石护栏复核） |
| `BATTLE_ACTIVE` | `Battle_Main` + `BattleHeroBtn_Root` | 左上 `Stage 1..9`、左下 `Auto`、或 `追击技能`/`中断技能`/`敌方吟唱中`/`自动战斗中无法操作` | 保持等待（战斗专属超时 ≥180s），可选点 `跳过该场次战斗` |
| `BATTLE_VICTORY` | `BattleResult_Main` | `获得经验` / `获得道具` / `下一关` / `自动进入下一关` | 通关计数 +1，优先点 `下一关`；小章末尾无 `下一关` 时点 `EXIT` 回选关页续推新章 |
| `BATTLE_DEFEAT` | `BattleFail_Main` | `失败了` / `召唤更多角色` 或底栏 `Redo`+`EXIT`（无胜利文本） | 连续战败计数 +1；未达上限点 `Redo` 重试，达上限立即 `DEFEAT_LIMIT` 停机 |
| `REWARD_OR_CONTINUE` | `Global_CongratulationGet_Frame`, `Global_VipUP_Frame` | `恭喜获得` / `新获得` / `提升至` / `请点任意处`（整屏无消费禁词） | 点击 `确定` / `OK` / `请点任意处`（抽卡界面的 `购买10个`/`召唤` 会被护栏阻断） |
| `STAMINA_EXHAUSTED` | `Global_MainUI_UseEnergy`, `Global_TextDialog` | `体力不足` / `购买体力` / `尚有体力药水还没使用` 或 `使用道具`+`使用`+`关闭` | **立即安全停机**（不花钻石、不自动喝药） |
| `SPEND_MODAL_BLOCKED` | `Global_TextDialog` (`Btn_diamond`), 礼包/商城页 | `确认消费钻石` / `购买10个` / `以钻石购买` / `是否花费` / 顶部货币加号栏禁区 | **双层硬拦截并立即停机**，保存标注现场截图至 `local_captures/` |
