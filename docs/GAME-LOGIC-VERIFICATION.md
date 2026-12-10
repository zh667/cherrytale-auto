# 游戏主线「讨伐」逻辑与文案核验记录

> 本文件仅记录从本地客户端结构与本地化表核验得出的**机制摘要与界面关键词结论**，不包含任何游戏原始文件、二进制内容或版权素材。

## 1. 核验来源与范围
- 网页端入口分析：`https://game.ero-labs.guru/cn/cloud_game.html?id=27&connect_type=1&connection_id=20` → 加载 Unity WebGL v2.3.0（画布固定尺寸 `1136×640`）。
- 本地客户端结构核验：`E:\game\CherryTale`（Unity `2020.3.49f1` IL2CPP，v2.3.0）的界面视图符号清单与本地简体中文文案表。
- 社区参考对照：`Cherrytale-Tool-One` 的主线推进业务流（仅借鉴主线章节/小章/星数宝箱/体力停止边界认知，**不采用其任何网络协议发包方案，也不复用其 GPL 代码**）。

## 2. 已核验的主线「讨伐」状态链路

| 阶段 | 客户端核心视图 / 符号证据 | 已核验简体中文 UI 关键词 | 自动化处理策略 |
|---|---|---|---|
| 入口与选关 | `AdventureSystem_UIView`, `StageSelectMainUi`, `StageSelectBtnUi`, `CheckNeedOpenNextSection` | `冒险`, `讨伐`, `返回讨伐`, `挑战`, `开始战斗` | 优先识别并点击 `开始战斗` / `挑战` / `讨伐` 进入推进 |
| 剧情跳过 | `SkipStoryBtn_UIComp`, `OnClickEvent_SkipStory`, `CreateSkipStoryBtn` | `跳过`, `秒跳过`, `跳过动画`, `跳过教学` | 识别到跳过按钮直接点击；若出现跳过确认弹窗（且无消费关键词）点击 `确认` |
| 战斗过程 | `Battle_PVEUIView`, `Btn_AutoFight`, `OnClick_SkipBattle`, `AutoBattle_EnableVip` | `准备自动战斗`, `自动战斗中无法操作`, `跳过战斗演出`, `跳过该场次战斗` | 战斗中默认等待，若检测到明确可点的 `跳过战斗演出` / `跳过`（非消费弹窗）可协助点击 |
| 战斗胜利与续推 | `BattleResult_UIView`, `GoNextSection`, `HaveNextSection`, `OnAutoFightingCountdownToNextSection` | `胜利`, `下一关`, `自动进入下一关`, `点击离开`, `点选关闭`, `继续`, `章节完成` | 胜利页优先点 `下一关`；若已有 `自动进入下一关` 倒计时可点 `下一关` 加速或等待；记录已通关计数 +1 |
| 章节终点 / 满星宝箱 | `IsRecievedFullStarReward`, `Get_ReceiveStarRewardRes` | `无下一关`, `此章节尚未解锁`, `星数奖励`, `开启宝箱`, `一键领取` | 遇到 `无下一关` 或 `此章节尚未解锁` 时安全停机并提示（后续版本可选扩展自动切章与领宝箱） |
| 战斗失败 | `BattleResult_Fail_UIView`, `BattleResult_Fail_R18_UIView` | `失败`, `失败了？`, `重新挑战` | 连续失败计数 +1；达到用户设定的失败上限（默认 2 次）立即安全停机，避免卡关白耗体力 |
| 体力耗尽 | `Global_MainUI_UseEnergy`, `IsEnergyNotEnoughToChallengeSection`, `NoEnergy`, `ShowUseEnergyPotion`, `BuyEnergyPacket` | `体力不足`, `购买体力`, `尚有体力药水还没使用，确定要以钻石购买体力吗？`, `体力月卡` | **直接安全停机**（不花钻石，不自动消耗药水） |
| 消费与钻石弹窗（硬拦截） | `DepositMain_UIView`, `GiftPackage_*`, `StrengthGiftPackage_UIView`, `Store_GlobalBuyUIView` | `确认消费钻石吗?`, `确认消费平台币吗?`, `确认购买`, `立即购买`, `单次购买`, `月卡购买`, `CP购买`, `购买礼包`, `购买讨伐次数`, `是否花费`, `前往储值`, `储值`, `特惠礼包`, `推荐礼包`, `新手礼包`, `首储礼包`, `限时福利开放` | 消费确认类弹窗**立即停机**；纯促销礼包弹窗仅允许点击明确的 `关闭`/`取消`/`点选关闭`，并经二次落点护栏复核 |
| 断线重连 | `OnDisconnectProcess`, `Reconnect`, `ReconnectAttempts` | `目前网路不稳断线了`, `断线，确认后重新登入游戏`, `网路异常，请尝试重新连接网路`, `资源下载逾时，将返回首页` | 确认整屏无消费词后点击 `确认` 重连，超过上限（默认 3 次）则停机 |

## 3. 待真机桌面校准项（V0.1 → V0.2）
1. 实测 Chrome 独立窗口（`Chrome_WidgetWin_1` / `Chrome_RenderWidgetHostHWND`）下 `PrintWindow(PW_RENDERFULLCONTENT)` 截图与 `PostMessage` 后台点击是否完全兼容 Unity WebGL 画布。
2. 收集 1 套真实讨伐流程截图（`capture` 命令存入本地 `local_captures/`），核对“当前最新可挑战关卡节点”的红点/图标特征，以及战斗内自动战斗按钮图标（无文字时需补本地模板图）。
