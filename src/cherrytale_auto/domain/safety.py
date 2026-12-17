from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .config_loader import SafetyRules
from .models import ActionKind, ActionPlan, FrameObservation, GuardVerdict, OcrBox, ScreenState, WELFARE_TABS

# Focused Traditional -> Simplified mapping covering verified Cherry Tale UI/safety terms
# so OCR glitches or zh-TW variants never slip past matching or spending guards.
_TRAD_TO_SIMP = str.maketrans(
    {
        "體": "体",
        "購": "购",
        "買": "买",
        "鑽": "钻",
        "儲": "储",
        "禮": "礼",
        "確": "确",
        "認": "认",
        "關": "关",
        "閉": "闭",
        "討": "讨",
        "險": "险",
        "開": "开",
        "戰": "战",
        "鬥": "斗",
        "跳": "跳",
        "過": "过",
        "勝": "胜",
        "敗": "败",
        "斷": "断",
        "線": "线",
        "網": "网",
        "連": "连",
        "異": "异",
        "無": "无",
        "獎": "奖",
        "勵": "励",
        "領": "领",
        "寶": "宝",
        "章": "章",
        "節": "节",
        "挑": "挑",
        "點": "点",
        "選": "选",
        "離": "离",
        "續": "续",
        "啟": "启",
        "動": "动",
        "進": "进",
        "數": "数",
        "藥": "药",
        "還": "还",
        "沒": "没",
        "費": "费",
        "幣": "币",
        "訂": "订",
        "閱": "阅",
        "遊": "游",
        "戲": "戏",
        "鎖": "锁",
        "廣": "广",
        "場": "场",
        "時": "时",
        "限": "限",
        "專": "专",
        "屬": "属",
        "畫": "画",
        "學": "学",
        "隊": "队",
        "編": "编",
        "設": "设",
        "為": "为",
        "請": "请",
        "嘗": "尝",
        "試": "试",
        "資": "资",
        "訊": "讯",
        "後": "后",
        "個": "个",
        "僅": "仅",
        "這": "这",
        "麼": "么",
        "嗎": "吗",
        "給": "给",
        "獻": "献",
        "經": "经",
        "驗": "验",
        "獲": "获",
        "處": "处",
        "觀": "观",
        "劇": "剧",
        "組": "组",
        "鍵": "键",
        "擊": "击",
        "陣": "阵",
        "條": "条",
        "種": "种",
        "類": "类",
        "煉": "炼",
        "術": "术",
        "輝": "辉",
        "跡": "迹",
        "選": "选",
        "篩": "筛",
        "準": "准",
        "備": "备",
        "風": "风",
        "闇": "暗",
        "衝": "冲",
        "鋒": "锋",
        "鎮": "镇",
        "輔": "辅",
        "應": "应",
        "圍": "围",
        "襲": "袭",
        "護": "护",
        "毀": "毁",
        "滅": "灭",
        "轟": "轰",
        "達": "达",
        "級": "级",
        "隱": "隐",
        "惡": "恶",
    }
)

_WHITESPACE_AND_PUNCT_RE = re.compile(r"[\s\[\]【】「」『』()（）<>《》:：,，.。!！?？·•\-_]+")


def normalize_text(text: str) -> str:
    """Normalize Chinese UI text (Trad->Simp + strip spaces/brackets/punctuation)."""
    translated = text.strip().translate(_TRAD_TO_SIMP).lower()
    return _WHITESPACE_AND_PUNCT_RE.sub("", translated)


@dataclass(frozen=True)
class ScreenSafetyFinding:
    """Result of Layer 1 full-screen safety inspection."""

    blocking_state: ScreenState | None
    reason: str
    matched_terms: tuple[str, ...] = ()


_PAID_MEAL_RE = re.compile(r"^(\d{1,3})开动$")


def banquet_paid_cost(obs: FrameObservation) -> int | None:
    """Diamonds the banquet 「开动」 button asks for once friends are seated, else None.

    With no friend the button reads 「免费开动」; each seated friend turns it into
    「<diamond icon> 7/15/24/31 开动」 (live 2026-12-17: 4 friends = 31). The price is an icon and
    a bare number, read as its own box or glued to 开动.
    """
    for b in obs.ocr_boxes:
        bn = normalize_text(b.text)
        m = _PAID_MEAL_RE.match(bn)
        if m:
            return int(m.group(1))
        if bn != "开动":
            continue
        for n in obs.ocr_boxes:
            nn = normalize_text(n.text)
            if nn.isdigit() and len(nn) <= 3 and abs(n.norm_y - b.norm_y) <= 0.03 and 0 < b.norm_x - n.norm_x <= 0.15:
                return int(nn)
    return None


class DiamondSafetyGuard:
    """Two-layer fail-closed safety guard against diamond spending and stamina purchase.

    Layer 1 (`inspect_screen`): scans all OCR texts on screen before any gameplay transition.
    Layer 2 (`verify_click`): called immediately before emitting any OS click event to inspect
    the target label, screen context, and every OCR box near the click coordinate.
    """

    _SAFE_DISMISS_EXACT = frozenset({"取消", "关闭", "点选关闭", "返回", "x", "×"})
    _CONFIRM_LABELS = frozenset({"确认", "确定", "ok", "yes"})
    # Proximity radius when the click sits on its own matched label (see verify_click step 5).
    _OWN_LABEL_RADIUS_NORM = 0.035
    _GIFT_PAGE_OK = frozenset(
        normalize_text(t)
        for t in ("免费", "领取", "返回", "返回主页", "点击空白处收起奖励", "关闭", "×", "x", "确定", "确认")
    )
    # Top-center currency & stamina "+" bar in Global_NoneStackUI_All (1136x640 canvas)
    _TOP_CURRENCY_BAR_ROI = (0.26, 0.0, 0.80, 0.10)
    # Benign passive reward phrases that contain "钻石" without representing a spend action
    _BENIGN_DIAMOND_SUBSTRINGS = ("免费钻石",)
    # Privilege descriptions, not a purchase prompt: the 福利 → VIP特权 page lists
    # "每日可购买体力上限提升至2次" (live 2026-12-11) and used to hard-stop the whole run.
    _BENIGN_STAMINA_SUBSTRINGS = ("购买体力上限", "购买金币上限")
    _BANQUET_INVITE_BLOCK_TERMS = ("一键邀请", "邀请好友")
    _GUILD_DIAMOND_DONATE_TERMS = ("中级捐献", "高级捐献")

    def __init__(self, rules: SafetyRules) -> None:
        self._rules = rules
        self._stamina_terms = tuple(
            (raw, normalize_text(raw)) for raw in rules.stamina_stop_phrases if normalize_text(raw)
        )
        self._spend_terms = tuple(
            (raw, normalize_text(raw))
            for raw in rules.hard_spend_stop_phrases
            if normalize_text(raw)
        )
        self._promo_terms = tuple(
            (raw, normalize_text(raw))
            for raw in rules.promo_dismiss_phrases
            if normalize_text(raw)
        )
        self._lobby_markers = tuple(
            (raw, normalize_text(raw))
            for raw in rules.lobby_marker_phrases
            if normalize_text(raw)
        )
        self._forbidden_click = tuple(
            (raw, normalize_text(raw))
            for raw in rules.forbidden_click_keywords
            if normalize_text(raw)
        )

    def _find_screen_matches(
        self,
        observation: FrameObservation,
        terms: tuple[tuple[str, str], ...],
        *,
        benign: tuple[str, ...] = (),
    ) -> tuple[str, ...]:
        parts = []
        for b in observation.ocr_boxes:
            norm = normalize_text(b.text)
            for phrase in benign:
                norm = norm.replace(phrase, "")
            parts.append(norm)
        joined = " ".join(parts)
        matched: list[str] = []
        for raw, norm in terms:
            if norm in joined:
                matched.append(raw)
        return tuple(dict.fromkeys(matched))

    def _looks_like_lobby(self, observation: FrameObservation) -> bool:
        """Main lobby has permanent shortcut icons (e.g. 特惠礼包) that are not modal popups."""
        if not self._lobby_markers:
            return False
        hits = self._find_screen_matches(observation, self._lobby_markers)
        return len(hits) >= 2

    # Left tab column of the 福利 page (live 2026-12-11). Its VIP特权 tab permanently shows
    # "VIP1专属礼包" as page content, which is not a popup to dismiss.
    _WELFARE_TABS = WELFARE_TABS

    def _looks_like_welfare_page(self, observation: FrameObservation) -> bool:
        tabs = {normalize_text(t) for t in self._WELFARE_TABS}
        hits = {
            normalize_text(b.text)
            for b in observation.ocr_boxes
            if b.norm_x < 0.20 and normalize_text(b.text) in tabs
        }
        return len(hits) >= 3

    def screen_has_any_spend_keyword(self, observation: FrameObservation) -> tuple[str, ...]:
        """Return any forbidden spend/currency keywords present anywhere on screen."""
        sanitized_parts: list[str] = []
        for b in observation.ocr_boxes:
            norm = normalize_text(b.text)
            for benign in self._BENIGN_DIAMOND_SUBSTRINGS:
                norm = norm.replace(benign, "")
            if norm:
                sanitized_parts.append(norm)
        joined = " ".join(sanitized_parts)
        matched: list[str] = []
        for raw, norm in self._forbidden_click:
            if norm and norm in joined:
                matched.append(raw)
        return tuple(dict.fromkeys(matched))

    def _is_use_energy_potion_modal(self, observation: FrameObservation) -> bool:
        """Detect decompiled `Global_MainUI_UseEnergy` stamina-item popup (`使用道具` + `使用` + `关闭`)."""
        norms = {normalize_text(b.text) for b in observation.ocr_boxes if b.text}
        return "使用道具" in norms and "使用" in norms and "关闭" in norms

    def inspect_screen(self, observation: FrameObservation) -> ScreenSafetyFinding:
        """Layer 1: classify hard-stop stamina/spend modals or promo popups."""
        stamina_hits = self._find_screen_matches(
            observation, self._stamina_terms, benign=self._BENIGN_STAMINA_SUBSTRINGS
        )
        if stamina_hits:
            return ScreenSafetyFinding(
                blocking_state=ScreenState.STAMINA_EXHAUSTED,
                reason=f"检测到体力不足/买体界面，按安全策略立即停机: {', '.join(stamina_hits)}",
                matched_terms=stamina_hits,
            )

        if self._is_use_energy_potion_modal(observation):
            return ScreenSafetyFinding(
                blocking_state=ScreenState.STAMINA_EXHAUSTED,
                reason="检测到体力药水补充弹窗（使用道具），按不自动喝药/不买体策略立即安全停机",
                matched_terms=("使用道具",),
            )

        spend_hits = self._find_screen_matches(observation, self._spend_terms)
        if spend_hits and set(spend_hits) <= {"购买礼包"} and self._looks_like_battle_fail_page(observation):
            # The defeat screen lists shortcuts 培养英雄 / 召唤更多英雄 / 购买礼包 / 市集, each with a
            # 「Go」 (live 2026-12-12: crusade stopped there as if a purchase was open). Those links
            # stay forbidden to click (verify_click); only the screen itself is not a spend modal.
            spend_hits = ()
        if spend_hits:
            return ScreenSafetyFinding(
                blocking_state=ScreenState.SPEND_MODAL_BLOCKED,
                reason=f"检测到钻石/消费确认弹窗，触发硬拦截停机: {', '.join(spend_hits)}",
                matched_terms=spend_hits,
            )

        if not self._looks_like_lobby(observation) and not self._looks_like_welfare_page(observation):
            promo_hits = self._find_screen_matches(observation, self._promo_terms)
            if promo_hits:
                return ScreenSafetyFinding(
                    blocking_state=ScreenState.PROMO_POPUP,
                    reason=f"检测到促销/礼包弹窗，仅允许安全关闭: {', '.join(promo_hits)}",
                    matched_terms=promo_hits,
                )

        return ScreenSafetyFinding(blocking_state=None, reason="ok")

    @staticmethod
    def _looks_like_battle_fail_page(observation: FrameObservation) -> bool:
        texts = [normalize_text(b.text) for b in observation.ocr_boxes]
        joined = "".join(texts)
        shortcuts = sum(k in joined for k in ("培养英雄", "召唤更多英雄", "市集"))
        gos = sum(t == "go" for t in texts)
        title = "failed" in joined or "战斗失败" in joined
        return shortcuts >= 2 and gos >= 2 and (title or shortcuts == 3)

    def _norm_distance(
        self, observation: FrameObservation, px: tuple[int, int], box: OcrBox
    ) -> float:
        vp = observation.viewport
        w = max(vp.width, 1)
        h = max(vp.height, 1)
        tx = (px[0] - vp.left) / w
        ty = (px[1] - vp.top) / h
        return math.hypot(tx - box.norm_x, ty - box.norm_y)

    def verify_click(self, observation: FrameObservation, plan: ActionPlan) -> GuardVerdict:
        """Layer 2: final non-bypassable check immediately prior to dispatching any click."""
        if plan.kind != ActionKind.CLICK:
            return GuardVerdict(allowed=True, reason="non-click action")

        if plan.target_px is None:
            return GuardVerdict(allowed=False, reason="点击动作缺少目标坐标，拒绝执行")

        # 0. Hard block top-center currency & stamina "+" bar (`Global_NoneStackUI_All`)
        vp = observation.viewport
        tx, ty = plan.target_px
        tx_norm = (tx - vp.left) / max(vp.width, 1)
        ty_norm = (ty - vp.top) / max(vp.height, 1)

        # Defeat page: the shortcut list (培养英雄 / 召唤更多英雄 / 购买礼包 / 市集 + 「Go」) leads to
        # shops; nothing in it may be clicked. Its bottom-right icons (统计 / 重新挑战 / 离开) stay.
        if 0.45 <= tx_norm and 0.22 <= ty_norm <= 0.80 and self._looks_like_battle_fail_page(observation):
            return GuardVerdict(allowed=False, reason="战败页右侧是去培养/召唤/买礼包/市集的快捷链接，拒绝点击")
        cx1, cy1, cx2, cy2 = self._TOP_CURRENCY_BAR_ROI
        if cx1 <= tx_norm <= cx2 and cy1 <= ty_norm <= cy2:
            return GuardVerdict(
                allowed=False,
                reason="点击坐标位于顶部钻石/金币/体力加号栏禁区，已硬拦截",
                matched_terms=("top_currency_bar",),
            )

        target_norm = normalize_text(plan.target_label or "")
        if plan.matched_box is not None and not target_norm:
            target_norm = normalize_text(plan.matched_box.text)

        # 1. Re-run Layer 1 screen check (defends against stale or synthetic plans).
        # The only click ever allowed on a stamina / buy-stamina dialog is an explicit
        # dismiss (`关闭` / `取消` / the title-bar close icon) flagged by the planner;
        # it still has to pass every proximity check below.
        finding = self.inspect_screen(observation)
        stamina_dismiss = (
            finding.blocking_state == ScreenState.STAMINA_EXHAUSTED
            and plan.allow_on_stamina_dismiss
            and target_norm in self._SAFE_DISMISS_EXACT
        )
        if (
            finding.blocking_state in (ScreenState.STAMINA_EXHAUSTED, ScreenState.SPEND_MODAL_BLOCKED)
            and not stamina_dismiss
        ):
            return GuardVerdict(
                allowed=False,
                reason=f"二次护栏拒绝点击：{finding.reason}",
                matched_terms=finding.matched_terms,
            )

        # 2. If screen is a promo/gift popup, strictly allow ONLY explicit safe dismiss buttons
        if finding.blocking_state == ScreenState.PROMO_POPUP:
            if not plan.allow_on_promo_dismiss or target_norm not in self._SAFE_DISMISS_EXACT:
                return GuardVerdict(
                    allowed=False,
                    reason=(
                        f"礼包/促销弹窗仅允许点击取消或关闭按钮，拒绝点击 '{plan.target_label}'"
                    ),
                    matched_terms=finding.matched_terms,
                )

        # 3. Banquet friend-invite diamond gate (ExtraEnergyData: 7~31 diamonds)
        is_banquet_invite_click = any(
            normalize_text(term) in target_norm for term in self._BANQUET_INVITE_BLOCK_TERMS
        )
        if is_banquet_invite_click and not plan.allow_banquet_invite:
            return GuardVerdict(
                allowed=False,
                reason="宴席「一键邀请好友」会消耗 7~31 钻石，当前未开启宴席钻石邀请开关，已拦截",
                matched_terms=("一键邀请",),
            )

        # 3a. The paid banquet button carries no spend word, only a diamond icon and the price.
        if (
            not plan.allow_banquet_invite
            and "开动" in target_norm
            and "免费" not in target_norm
            and banquet_paid_cost(observation) is not None
        ):
            return GuardVerdict(
                allowed=False,
                reason="宴席已选了好友，「开动」要花钻石；没开「宴席花钻邀请好友」开关，已拦截",
                matched_terms=("开动",),
            )

        # 3b. Hard-block Guild middle/high diamond donations (AllianceDonateData: 50/200 diamonds)
        for g_term in self._GUILD_DIAMOND_DONATE_TERMS:
            if normalize_text(g_term) in target_norm:
                return GuardVerdict(
                    allowed=False,
                    reason=f"公会「{g_term}」消耗钻石，仅允许初级金币捐献，已硬拦截",
                    matched_terms=(g_term,),
                )

        # The lobby's 「特惠礼包」 shortcut (top-right icon row) only opens the page, which holds the
        # 免费礼包 tab; every price / 购买 button on that page stays blocked by the checks below.
        gift_entry = (
            target_norm == "特惠礼包"
            and tx_norm >= 0.75
            and ty_norm <= 0.25
            and self._looks_like_lobby(observation)
            and any(
                normalize_text(b.text) == "特惠礼包" and self._norm_distance(observation, (tx, ty), b) <= 0.02
                for b in observation.ocr_boxes
            )
        )

        # A left-column tab of the 特惠礼包 page (e.g. 「钻石」, which holds 每日免费钻石) only switches
        # the view; the cards' price / 购买 buttons are on the right and stay checked.
        on_gift_page = any(
            normalize_text(b.text) == "特惠礼包" and b.norm_x <= 0.22 and b.norm_y <= 0.09
            for b in observation.ocr_boxes
        )
        # Scrolling that tab list (the runner checks both drag ends as clicks) is no tap at all.
        list_drag = plan.drag_to_px is not None and (plan.drag_to_px[0] - vp.left) / max(vp.width, 1) <= 0.20
        gift_tab = (
            on_gift_page
            and tx_norm <= 0.20
            and ty_norm >= 0.09
            and (
                list_drag
                or (
                    plan.matched_box is not None
                    and self._norm_distance(observation, (tx, ty), plan.matched_box) <= 0.02
                )
            )
        )

        # On the 特惠礼包 page a price button shows only a number (`11800`, `700`): there the right-hand
        # area takes only free claims, the free-gift tabs and leaving/closing.
        top_tab_strip = 0.08 <= ty_norm <= 0.16  # tabs only switch the view (one may read just 「4週」)
        if on_gift_page and tx_norm > 0.22 and not (
            target_norm in self._GIFT_PAGE_OK or "免费礼" in target_norm or top_tab_strip
        ):
            return GuardVerdict(
                allowed=False,
                reason=f"特惠礼包页只允许点「免费」「领取」、免费礼页签和返回/关闭，「{plan.target_label}」已拦截",
                matched_terms=("特惠礼包",),
            )

        # 3c. Check target label itself for forbidden keywords
        for raw, norm in self._forbidden_click:
            if gift_entry or gift_tab:
                break
            if norm and norm in target_norm:
                # Permit explicit free welfare claim ("免费礼包" / "免费领取") when zero price digits exist
                if "免费" in target_norm and raw in ("礼包", "特惠", "福利"):
                    continue
                # 订阅/月卡 → the 「月卡免费礼包」 top tab holds only the owned cards' free gifts.
                if target_norm == "月卡免费礼包" and raw == "月卡":
                    continue
                if plan.allow_banquet_invite and is_banquet_invite_click and raw in ("钻石", "消耗"):
                    continue
                return GuardVerdict(
                    allowed=False,
                    reason=f"点击目标文本命中消费禁词 '{raw}'，已拦截",
                    matched_terms=(raw,),
                )

        # 4. Never click generic "确认/确定" when ANY forbidden spend/currency word is on screen
        if target_norm in self._CONFIRM_LABELS:
            screen_spend = self.screen_has_any_spend_keyword(observation)
            if screen_spend:
                return GuardVerdict(
                    allowed=False,
                    reason=(
                        "当前画面含消费/货币关键词，禁止点击通用确认按钮: "
                        + ", ".join(screen_spend)
                    ),
                    matched_terms=screen_spend,
                )

        # 5. Inspect every OCR box containing or within safety radius of the click coordinate
        radius = self._rules.click_proximity_radius_norm
        tx, ty = plan.target_px
        # A click aimed at the centre of its own (non-forbidden) label on an ordinary screen only
        # has to keep clear of labels about as close as that one; lobby icon rows put a neighbour
        # (`特惠礼包` / `召唤` beside `福利`) ~0.06 away. Dialogs keep the full radius.
        own = plan.matched_box
        if (
            finding.blocking_state is None
            and own is not None
            and self._norm_distance(observation, (tx, ty), own) <= 0.02
        ):
            radius = min(radius, self._OWN_LABEL_RADIUS_NORM)
        # The top-left back arrow sits next to the page title (`< 市集`, `< 特惠礼包`): leaving such a
        # page is the safe move, yet the title is a spend word (live 2026-12-12: a run started on
        # the 市集 page stopped at once). Only the title strip is ignored for that one click.
        back_arrow = target_norm == "返回" and tx_norm <= 0.08 and ty_norm <= 0.10
        nearby_hits: list[str] = []
        for box in observation.ocr_boxes:
            box_norm = normalize_text(box.text)
            if not box_norm:
                continue
            if back_arrow and box.norm_x <= 0.22 and box.norm_y <= 0.09:
                continue
            if gift_entry and box_norm == "特惠礼包":
                continue
            if gift_tab and box.norm_x <= 0.22:
                continue
            # 「黄金月卡免费赠礼」 names the free daily gift of an owned month card (live 2026-12-17).
            if "免费" in box_norm and any(k in box_norm for k in ("免费礼包", "免费领取", "免费钻石", "免费赠礼")):
                continue
            inside = box.bbox.contains(tx, ty)
            near = self._norm_distance(observation, (tx, ty), box) <= radius
            if inside or near:
                for g_term in self._GUILD_DIAMOND_DONATE_TERMS:
                    if normalize_text(g_term) in box_norm:
                        nearby_hits.append(g_term)
                if not plan.allow_banquet_invite:
                    for b_term in self._BANQUET_INVITE_BLOCK_TERMS:
                        if normalize_text(b_term) in box_norm:
                            nearby_hits.append(b_term)
                for raw, norm in self._forbidden_click:
                    if plan.allow_banquet_invite and raw in ("钻石", "消耗"):
                        continue
                    if norm in box_norm:
                        nearby_hits.append(raw)

        if nearby_hits:
            uniq = tuple(dict.fromkeys(nearby_hits))
            return GuardVerdict(
                allowed=False,
                reason=f"点击落点邻域命中消费禁词: {', '.join(uniq)}",
                matched_terms=uniq,
            )

        return GuardVerdict(allowed=True, reason="guard passed")
