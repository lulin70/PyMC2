"""V5c 整备壳（官方后勤壳三屏位图化）：机库/购买/驾驶员——结算后战役整备 GUI。

直源依据（MissionBegin.cpp:276/324/302）：MCL_MB_Layout.fit（MechBayScreen，
MechBayStatic0..68+Button0..7）、mcl_m$.fit（MechPurchaseScreen，Static0..38+
Button0..4）、MCL_PR_Layout.fit（PilotReadyScreen，PilotReadyStatic0..74+Button0..4）。
三屏 BACK/PLAY 均为标准角（5,536)/(666,536) 128×59——与 mcl_mc/mcl_mn 同几何
（画布 800×600，窗口居中偏移 240,60）。

流程（官方战役壳语义映射 PyMC2 整备）：结算胜利 → 修理自动执行（repair_cost/
repair 复用，摘要行入屏）→ 机库屏（名册+修理+RP）→ PLAY → 购买屏（RP≥40 交互
购入，refit.hire 复用；ESC/BACK 跳过）→ PLAY → 驾驶员屏（名册指派摘要）→
PLAY → 返回（战役循环进下一任务）。BACK = 快进结束整备。

无资产回退：layouts 任一 None → 调用方走现状 print 流程逐字节不变（守卫在
main._run_refit_phase）。绘制纯呈现（数据同源 CampaignState/RefitService），
交互事件由 run_refit_shell 循环消费——单测可注入事件直测。"""

from __future__ import annotations

import pygame

from pymc2.presentation.fonts import load_ui_font
from pymc2.services.campaign_state import C_BILLS, CampaignState
from pymc2.services.refit_service import HIRE_COST_RP, RefitService

# 官方画布几何（三屏一致）：800×600 + 标准角按钮（dest 直源）。
CANVAS_SIZE = (800, 600)
BACK_DEST = (5, 536)
PLAY_DEST = (666, 536)
BUY_ROW_DEST = (60, 92)  # 购买屏首行（购入行动）画布锚点——点击区 (60,92,420,26)+offset
BACK_LABEL = "跳过"
PLAY_LABELS = {"bay": "继续", "purchase": "下一步", "pilot": "完成"}

_TITLE = (255, 210, 90)
_TEXT = (225, 228, 232)
_DIM = (150, 158, 166)
_ACCENT = (120, 200, 120)


def _font(size: int) -> pygame.font.Font | None:
    font, _has_cjk = load_ui_font(size)
    return font


def corner_rects(layout: object, offset: tuple[int, int]) -> dict[str, pygame.Rect]:
    """官方 BACK/PLAY 角按钮屏幕矩形（按 dest 直源匹配；缺板 → 键盘-only）。"""
    rects: dict[str, pygame.Rect] = {}
    ox, oy = offset
    for piece in layout.pieces:  # type: ignore[attr-defined]
        if piece.dest == BACK_DEST:
            rects["back"] = pygame.Rect(
                piece.dest[0] + ox, piece.dest[1] + oy, piece.surface.get_width(), piece.surface.get_height()
            )
        elif piece.dest == PLAY_DEST:
            rects["play"] = pygame.Rect(
                piece.dest[0] + ox, piece.dest[1] + oy, piece.surface.get_width(), piece.surface.get_height()
            )
    return rects


def _blit_pieces(screen: pygame.Surface, layout: object, offset: tuple[int, int]) -> None:
    ox, oy = offset
    for piece in layout.pieces:  # type: ignore[attr-defined]
        screen.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))


def _blit_label(
    screen: pygame.Surface,
    layout: object,
    offset: tuple[int, int],
    dest: tuple[int, int],
    label: str,
    color: tuple[int, int, int],
) -> None:
    ox, oy = offset
    for piece in layout.pieces:  # type: ignore[attr-defined]
        if piece.dest == dest:
            text = _font(20)
            if text is not None:
                rendered = text.render(label, True, color)
                screen.blit(
                    rendered,
                    rendered.get_rect(
                        center=(
                            piece.dest[0] + ox + piece.surface.get_width() // 2,
                            piece.dest[1] + oy + piece.surface.get_height() // 2,
                        )
                    ),
                )
            return


def _roster_rows(state: CampaignState, refit: RefitService) -> list[str]:
    """名册行（机库屏）：id + HULL% + 修理价（0 = 满甲）。"""
    rows = []
    for mech in state.roster:
        cost = refit.repair_cost(mech)
        rows.append(
            f"{mech.id}  HULL {mech.hull_ratio * 100:.0f}%  " + ("满甲" if cost <= 0 else f"修理 -{cost} {C_BILLS}")
        )
    return rows


def _pilot_rows(state: CampaignState) -> list[str]:
    """驾驶员行（驾驶员屏）：名/军衔/kills/指派机甲。"""
    rows = []
    for mech in state.roster:
        pilot = getattr(mech, "pilot", None)
        if pilot is None:
            rows.append(f"{mech.id}  ——（无驾驶员）")
        else:
            rows.append(f"{pilot.name}  {pilot.rank.name}  K{pilot.kills}  → {mech.id}")
    return rows


def _draw_backdrop(
    screen: pygame.Surface,
    layout: object,
    offset: tuple[int, int],
    play_label: str,
    title: str,
    header: str,
    rows: list[str],
    footer: str,
    accent_row: int = -1,
) -> None:
    """三屏共用绘制：官方 pieces 铺底 + 标题/表头/行列表/页脚 + 角按钮文案。"""
    screen.fill((0, 0, 0))  # 官方拼贴不满窗（800×600）——清屏防跨屏文字残留
    _blit_pieces(screen, layout, offset)
    ox, oy = offset
    font_title, font_row, font_small = _font(22), _font(18), _font(16)
    if font_title is None:
        return
    screen.blit(font_title.render(title, True, _TITLE), (ox + 40, oy + 12))
    if font_row is not None:
        screen.blit(font_row.render(header, True, _DIM), (ox + 60, oy + 70))
        y = oy + 96
        for index, row in enumerate(rows[:14]):
            color = _ACCENT if index == accent_row else _TEXT
            screen.blit(font_row.render(row, True, color), (ox + 60, y))
            y += 24
    if font_small is not None:
        screen.blit(font_small.render(footer, True, _DIM), (ox + 60, oy + 470))
    _blit_label(screen, layout, offset, BACK_DEST, BACK_LABEL, _TEXT)
    _blit_label(screen, layout, offset, PLAY_DEST, play_label, _TITLE)


# B5 驾驶员阶段行几何（_draw_backdrop 行原点/步距直通——点击命中同源）；
# SHELL_OFFSET = run_refit_shell 画布居中常量（行命中与绘制同源）。
PILOT_ROW_ORIGIN = (60, 96)
PILOT_ROW_STEP = 24
PILOT_ROW_MAX = 14
SHELL_OFFSET = (240, 60)


def _pilot_stage_rows(state: CampaignState) -> tuple[list[str], list[tuple[str, int | str]]]:
    """驾驶员阶段行与动作表：池行（assign, 池下标）→ 名册行（unassign, 机甲 id）。

    官方 PilotReadyScreen 语义直源：候选驾驶员 ENTER/点击 = PR_MSG_ADD 指派；
    在册驾驶员 ENTER/点击 = PR_MSG_REMOVE 撤编回池（人员不丢失）。"""
    rows: list[str] = []
    actions: list[tuple[str, int | str]] = []
    for index, entry in enumerate(state.pilot_pool):
        rows.append(f"[候选] {entry.get('name', '?')}  R{entry.get('rank', 0)}  → ENTER/点击 指派")
        actions.append(("assign", index))
    for mech in state.roster:
        pilot = getattr(mech, "pilot", None)
        label = "——（无驾驶员）" if pilot is None else f"{pilot.name}  K{pilot.kills}"
        rows.append(f"[在册] {mech.id}  {label}  → ENTER/点击 撤编回池")
        actions.append(("unassign", mech.id))
    return rows[:PILOT_ROW_MAX], actions[:PILOT_ROW_MAX]


class RefitShellState:
    """整备壳状态机（可测单点）：stage 0=机库 1=购买 2=驾驶员；hired=已购入机甲 id。

    handle_refit_event 返回动作哨兵：'quit'（QUIT）/'skip'（BACK/ESC 快进）/
    'hire'（购入一台）/'assign'（池→机甲指派）/'unassign'（撤编回池）/'move'
    （驾驶员行光标）/None/''/'done'（三屏走完）。"""

    def __init__(self) -> None:
        self.stage = 0
        self.hired: list[str] = []
        self.selected_row = 0  # B5：驾驶员阶段行光标（↑↓/点击同源）

    def handle_refit_event(
        self,
        state: CampaignState,
        refit: RefitService,
        event: pygame.event.Event,
        rects: dict[str, pygame.Rect],
    ) -> str:
        """事件 → 动作（契约表）：键盘 ENTER/ESC 与官方角按钮点击同效。"""
        if event.type == pygame.QUIT:
            return "quit"
        clicked_back = (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and "back" in rects
            and rects["back"].collidepoint(event.pos)
        )
        clicked_play = (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and "play" in rects
            and rects["play"].collidepoint(event.pos)
        )
        afford = state.requisition_points >= HIRE_COST_RP
        # 购买屏：购入行可点（首行区）——ENTER 同效（RP 不足时为普通推进）。
        buy_row = pygame.Rect(BUY_ROW_DEST[0] + 240, BUY_ROW_DEST[1] + 60, 420, 26)
        clicked_buy = (
            self.stage == 1
            and afford
            and event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and buy_row.collidepoint(event.pos)
        )
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE or clicked_back:
            return "skip"  # BACK/ESC = 快进结束整备（进下一任务）
        if clicked_buy:
            hired_mech = refit.hire(state)
            if hired_mech is not None:
                self.hired.append(hired_mech.id)
            return "hire"
        if self.stage == 2:
            action = self._handle_pilot_stage(state, refit, event)
            if action is not None:
                return action  # 驾驶员阶段行交互（assign/unassign/move）——不推进屏
        enter = event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
        if enter or clicked_play:
            if self.stage == 1 and afford and enter and not clicked_play:
                hired_mech = refit.hire(state)  # 购买屏 ENTER = 购入一台（不推进）
                if hired_mech is not None:
                    self.hired.append(hired_mech.id)
                return "hire"
            self.stage += 1
            if self.stage > 2:
                return "done"
        return ""

    def _handle_pilot_stage(self, state: CampaignState, refit: RefitService, event: pygame.event.Event) -> str | None:
        """B5 驾驶员阶段行交互（官方 PR_MSG_ADD/REMOVE 直源语义）：↑↓ 选行、
        ENTER/点击池行 = 指派（目标 = 选中名册行，无选中 → 首台）、名册行 = 撤编
        回池。返回 None = 未消费（交回通用推进：PLAY/ENTER 无行时推进）。"""
        rows, actions = _pilot_stage_rows(state)
        if not actions:
            return None  # 池空且名册空 → 通用推进（原语义）
        self.selected_row = min(self.selected_row, len(rows) - 1)
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self.selected_row = (self.selected_row - 1) % len(rows)
                return "move"
            if event.key in (pygame.K_DOWN, pygame.K_s):
                self.selected_row = (self.selected_row + 1) % len(rows)
                return "move"
        clicked_row: int | None = None
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            ox, oy = SHELL_OFFSET
            for index in range(len(rows)):
                row_rect = pygame.Rect(
                    ox + PILOT_ROW_ORIGIN[0],
                    oy + PILOT_ROW_ORIGIN[1] + index * PILOT_ROW_STEP,
                    520,
                    PILOT_ROW_STEP,
                )
                if row_rect.collidepoint(event.pos):
                    clicked_row = index
                    break
            if clicked_row is None:
                return None  # 点击未命中行（角按钮等）→ 交回通用处理（PLAY 推进）
        elif not (event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)):
            return None  # 非行交互事件（QUIT 交回通用处理）
        index = clicked_row if clicked_row is not None else self.selected_row
        if index >= len(actions):
            return None
        kind, target = actions[index]
        self.selected_row = index
        if kind == "assign":
            pool_index = int(target)
            roster_ids = [mech.id for mech in state.roster if mech.alive]
            target_id = roster_ids[0] if roster_ids else ""  # 官方图标选中语义 MVP：首台存活名册机甲
            return "assign" if target_id and refit.assign_pilot_from_pool(state, pool_index, target_id) else None
        return "unassign" if refit.unassign_pilot(state, str(target)) else None


def run_refit_shell(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    state: CampaignState,
    refit: RefitService,
    summary_lines: list[str],
    layouts: tuple[object, object, object],
    artwork: pygame.Surface | None = None,
) -> bool:
    """整备壳事件循环（契约表）：机库 → 购买 → 驾驶员 三屏推进。

    layouts = (mech_bay, purchase, pilot_ready) 全非 None（调用方守卫）；
    artwork = 购买屏机甲立绘（B6——mech_artwork A 姿态；None → 现状逐字节不变）；
    返回 False = QUIT（战役循环收口）。修理已在调用方自动执行（summary_lines
    入机库屏）；购买交互（refit.hire 复用——RP≥40 每次一台，屏内刷新）。"""
    offset = SHELL_OFFSET  # 官方 800×600 画布 → 1280×720 窗口居中（B5 行命中同源）
    bay, purchase, pilot = layouts
    shell = RefitShellState()
    rects_by_stage = [corner_rects(bay, offset), corner_rects(purchase, offset), corner_rects(pilot, offset)]

    def _draw() -> None:
        _draw_refit_stage(screen, offset, state, refit, summary_lines, bay, purchase, pilot, shell, artwork)

    while True:
        _draw()
        pygame.display.flip()
        clock.tick(60)
        for event in pygame.event.get():
            action = shell.handle_refit_event(state, refit, event, rects_by_stage[shell.stage])
            if action == "quit":
                return False
            if action == "skip":
                return True
            if action == "done":
                return True


def _draw_refit_stage(
    screen: pygame.Surface,
    offset: tuple[int, int],
    state: CampaignState,
    refit: RefitService,
    summary_lines: list[str],
    bay: object,
    purchase: object,
    pilot: object,
    shell: RefitShellState,
    artwork: pygame.Surface | None,
) -> None:
    """三屏绘制单点（e2e 截图消费）：stage 0=机库 1=购买（B6 立绘） 2=驾驶员。"""
    if shell.stage == 0:
        _draw_backdrop(
            screen,
            bay,
            offset,
            PLAY_LABELS["bay"],
            "MECH BAY — 机库",
            "单位 / 装甲 / 修理",
            summary_lines + _roster_rows(state, refit),
            f"{C_BILLS} {state.requisition_points}   ENTER/继续 → 购买   ESC/跳过整备",
        )
    elif shell.stage == 1:
        afford = state.requisition_points >= HIRE_COST_RP
        # B4 官方 NOT_ENOUGH_RESOURCE_POINTS 语义：余额不足显示拒绝反馈（可推进不阻塞）。
        rows = [
            f"购入新机甲  -{HIRE_COST_RP} {C_BILLS}（点击/ENTER）" if afford else f"{C_BILLS} 不足（需 {HIRE_COST_RP}）"
        ]
        rows += [f"  + {mech_id}" for mech_id in shell.hired] or ["  （尚未购入）"]
        _draw_backdrop(
            screen,
            purchase,
            offset,
            PLAY_LABELS["purchase"],
            "PURCHASE — 购买",
            "可用行动",
            rows,
            f"{C_BILLS} {state.requisition_points}   ENTER=购入   ESC/下一步",
            accent_row=0 if afford else -1,
        )
        if artwork is not None:  # B6 官方机甲立绘（A 姿态，画布右侧商品区）
            screen.blit(artwork, (offset[0] + 500, offset[1] + 110))
    else:
        pilot_rows, _pilot_actions = _pilot_stage_rows(state)
        _draw_backdrop(
            screen,
            pilot,
            offset,
            PLAY_LABELS["pilot"],
            "PILOTS — 驾驶员",
            "候选驾驶员（指派）/ 名册（撤编回池）",
            pilot_rows,
            f"{C_BILLS} {state.requisition_points}   ENTER/点击=指派·撤编  ESC/完成 → 下一任务",
            accent_row=shell.selected_row if pilot_rows else -1,
        )
