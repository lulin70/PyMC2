"""驾驶员分配界面（W8 2.11，D6）：R 键全屏面板，三技能×五军衔卡片 + 拖拽换绑。

布局（1280×720，对齐 mech_lab 分派模式：roster 激活时战斗输入/推进挂起，战局状态
不变）：上半 = 驾驶员卡片流（名 / PILOTING-SENSORS-GUNNERY 三条 rank 档条 / kills /
use+success 双计数），下半 = 机甲槽位（名册或参战副本，由 state.units 决定两态）。

交互：
- 鼠标拖拽：卡片（抓住该驾驶员）↔ 槽位（放下换绑，交换语义：被换者回原槽）；
- 键盘降级：←/→ 移动槽位光标，Enter 抓起/放下（交换同拖拽），Esc 取消；
- 服务层路径：变更一律经 state.on_assign（main 注入 assign_pilot 包装，FR-4.5
  headless 直调服务层 API 直测路径必通）。

渲染纯程序化绘制（无资产依赖，项目口径）；数据同源：卡片双计数直读 Pilot.skill_stats
（U32 断言口径）。
"""

from __future__ import annotations

from collections.abc import Callable

import pygame

from pymc2.domain.entities.mech import Mech
from pymc2.domain.entities.pilot import Pilot, PilotRank, PilotSkill

# ---------------------------------------------------------------------------
# 布局常量（1280×720）
# ---------------------------------------------------------------------------

PANEL_HEADER_RECT = pygame.Rect(10, 10, 1260, 36)
CARD_AREA_RECT = pygame.Rect(10, 54, 1260, 260)
SLOT_AREA_RECT = pygame.Rect(10, 322, 1260, 240)
FOOTER_RECT = pygame.Rect(10, 570, 1260, 140)

CARD_WIDTH = 300
CARD_HEIGHT = 118
CARD_GAP = 12
SLOT_WIDTH = 240
SLOT_HEIGHT = 90

_SKILL_LABELS: tuple[tuple[str, PilotSkill], ...] = (
    ("PIL", PilotSkill.PILOTING),
    ("SEN", PilotSkill.SENSORS),
    ("GUN", PilotSkill.GUNNERY),
)
_RANK_NAME_WIDTH = 56  # rank 条内军衔名宽度（GREEN/REGULAR/...）

_BG = (24, 26, 30)
_PANEL = (40, 44, 52)
_TEXT = (230, 230, 230)
_DIM = (150, 150, 150)
_ACCENT = (90, 160, 255)
_OK = (60, 180, 90)
_SLOT = (70, 76, 88)
_DRAG = (220, 170, 60)


class PilotPanelState:
    """驾驶员面板运行时状态：槽位单位集合（两态由构造方决定）+ 拖拽/光标状态。"""

    def __init__(
        self,
        units: list[Mech],
        on_assign: Callable[[Mech, Pilot], bool] | None = None,
    ) -> None:
        self.units = list(units)
        self.on_assign = on_assign  # main 注入 assign_pilot 包装（服务层单一换绑路径）
        self.phase: str = "idle"  # idle | dragging
        self.drag_pilot: Pilot | None = None
        self.drag_source: Mech | None = None  # 抓起时的原槽位（交换用）
        self.drag_pos: tuple[int, int] | None = None
        self.cursor: int = 0  # 键盘降级槽位光标
        self.error_line: str | None = None
        self.error_frames: int = 0
        self.font: pygame.font.Font | None = None
        try:
            pygame.font.init()
            self.font = pygame.font.Font(None, 18)
        except Exception:  # noqa: BLE001 - 无字体环境降级为无标签
            self.font = None

    # -- 数据视图 --

    def pilots(self) -> list[Pilot]:
        """驾驶员卡片流（槽位单位集合按 pilot 身份去重，保槽位序）。"""
        seen: set[int] = set()
        result: list[Pilot] = []
        for unit in self.units:
            pilot = unit.pilot
            if pilot is None or id(pilot) in seen:
                continue
            seen.add(id(pilot))
            result.append(pilot)
        return result

    def unit_of(self, pilot: Pilot) -> Mech | None:
        """驾驶员当前绑定槽位（无则 None）。"""
        return next((unit for unit in self.units if unit.pilot is pilot), None)

    def show_error(self, message: str) -> None:
        self.error_line = message
        self.error_frames = 120


def _card_rect(index: int) -> pygame.Rect:
    """第 index 张驾驶员卡片的屏幕矩形。"""
    return pygame.Rect(16 + index * (CARD_WIDTH + CARD_GAP), 86, CARD_WIDTH, CARD_HEIGHT)


def _slot_rect(index: int) -> pygame.Rect:
    """第 index 个机甲槽位的屏幕矩形。"""
    return pygame.Rect(16 + index * (SLOT_WIDTH + 16), 350, SLOT_WIDTH, SLOT_HEIGHT)


def _slot_at(pos: tuple[int, int], units: list[Mech]) -> Mech | None:
    """命中检测：槽位矩形 → 对应机甲（无则 None）。"""
    for index in range(len(units)):
        if _slot_rect(index).collidepoint(pos):
            return units[index]
    return None


def _card_at(pos: tuple[int, int], state: PilotPanelState) -> Pilot | None:
    """命中检测：卡片矩形 → 对应驾驶员（无则 None）。"""
    for index, pilot in enumerate(state.pilots()):
        if _card_rect(index).collidepoint(pos):
            return pilot
    return None


def _assign(state: PilotPanelState, mech: Mech, pilot: Pilot) -> None:
    """经服务层回调换绑（None 回调 = 仅状态机演示，不落绑定）。"""
    if state.on_assign is None:
        return
    if not state.on_assign(mech, pilot):
        state.show_error(f"assign failed: {mech.id}")


def _swap(state: PilotPanelState, target: Mech) -> None:
    """交换换绑（FR-4.2）：抓起驾驶员 → 目标槽；被换者回原槽。"""
    pilot = state.drag_pilot
    source = state.drag_source
    state.drag_pilot = None
    state.drag_source = None
    state.drag_pos = None
    state.phase = "idle"
    if pilot is None or target.pilot is pilot:
        return
    previous = target.pilot
    _assign(state, target, pilot)
    if previous is not None and source is not None and source is not target:
        _assign(state, source, previous)


def handle_pilot_event(state: PilotPanelState, event: pygame.event.Event) -> bool:
    """处理面板事件；返回 True 表示已消费（不落入战斗输入路径，I7 语义）。"""
    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
        pilot = _card_at(event.pos, state)
        if pilot is not None:
            state.phase = "dragging"
            state.drag_pilot = pilot
            state.drag_source = state.unit_of(pilot)
            state.drag_pos = event.pos
            return True
        return _slot_at(event.pos, state.units) is not None
    if event.type == pygame.MOUSEMOTION and state.phase == "dragging":
        state.drag_pos = event.pos
        return True
    if event.type == pygame.MOUSEBUTTONUP and event.button == 1 and state.phase == "dragging":
        target = _slot_at(event.pos, state.units)
        if target is not None:
            _swap(state, target)
        else:
            state.phase = "idle"
            state.drag_pilot = None
            state.drag_source = None
            state.drag_pos = None
        return True
    if event.type == pygame.KEYDOWN:
        if event.key in (pygame.K_LEFT, pygame.K_a):
            state.cursor = max(0, state.cursor - 1)
            return True
        if event.key in (pygame.K_RIGHT, pygame.K_d):
            state.cursor = min(max(0, len(state.units) - 1), state.cursor + 1)
            return True
        if event.key == pygame.K_RETURN:
            unit = state.units[state.cursor] if state.units else None
            if unit is None:
                return True
            if state.phase == "dragging":
                _swap(state, unit)
            elif unit.pilot is not None:
                state.phase = "dragging"
                state.drag_pilot = unit.pilot
                state.drag_source = unit
                state.drag_pos = _slot_rect(state.cursor).center
            return True
        if event.key == pygame.K_ESCAPE and state.phase == "dragging":
            state.phase = "idle"
            state.drag_pilot = None
            state.drag_source = None
            state.drag_pos = None
            return True
    return state.phase == "dragging"


# ------------------------------------------------------------------ 程序化绘制


def _rank_bar(surface: pygame.Surface, font: pygame.font.Font, label: str, rank: int, rect: pygame.Rect) -> None:
    """单技能 rank 条：标签 + 五段档位格（0-4 点亮）+ 军衔名。"""
    surface.blit(font.render(f"{label}", True, _DIM), (rect.x, rect.y - 2))
    name = PilotRank(max(0, min(4, rank))).name
    surface.blit(font.render(name, True, _TEXT), (rect.x + 34, rect.y - 2))
    cell_w, cell_h, gap = 20, 10, 3
    x = rect.x + _RANK_NAME_WIDTH + 10
    for step in range(5):
        cell = pygame.Rect(x + step * (cell_w + gap), rect.y, cell_w, cell_h)
        color = _ACCENT if step <= rank else _SLOT
        pygame.draw.rect(surface, color, cell, border_radius=2)


def draw_pilot_panel(surface: pygame.Surface, state: PilotPanelState) -> None:
    """整屏绘制驾驶员面板（纯程序化，无资产依赖）。"""
    surface.fill(_BG)
    font = state.font
    if font is None:
        return

    # 头部
    pygame.draw.rect(surface, _PANEL, PANEL_HEADER_RECT, border_radius=4)
    surface.blit(font.render("PILOT ROSTER", True, _ACCENT), (PANEL_HEADER_RECT.x + 10, PANEL_HEADER_RECT.y + 9))
    surface.blit(
        font.render("Drag pilot card onto a mech slot (swap)  |  <-/-> + Enter  |  R: return to battle", True, _DIM),
        (PANEL_HEADER_RECT.x + 150, PANEL_HEADER_RECT.y + 9),
    )

    # 上半：驾驶员卡片流
    pygame.draw.rect(surface, _PANEL, CARD_AREA_RECT, border_radius=4)
    for index, pilot in enumerate(state.pilots()):
        rect = _card_rect(index)
        pygame.draw.rect(surface, _SLOT, rect, border_radius=4)
        pygame.draw.rect(surface, _ACCENT if state.drag_pilot is pilot else (56, 60, 70), rect, 1, border_radius=4)
        surface.blit(font.render(pilot.name, True, _TEXT), (rect.x + 10, rect.y + 6))
        surface.blit(font.render(f"KILLS {pilot.kills}", True, _TEXT), (rect.x + CARD_WIDTH - 110, rect.y + 6))
        bar_y = rect.y + 30
        for label, skill in _SKILL_LABELS:
            _rank_bar(surface, font, label, pilot.rank_of(skill), pygame.Rect(rect.x + 10, bar_y, 0, 0))
            bar_y += 22
        stats = pilot.skill_stats.get(PilotSkill.GUNNERY)
        uses = stats.uses if stats is not None else 0
        successes = stats.successes if stats is not None else 0
        surface.blit(
            font.render(f"SHOTS {uses}  HITS {successes}", True, _DIM),
            (rect.x + 10, rect.y + CARD_HEIGHT - 24),
        )

    # 下半：机甲槽位
    pygame.draw.rect(surface, _PANEL, SLOT_AREA_RECT, border_radius=4)
    surface.blit(font.render("MECH SLOTS", True, _DIM), (SLOT_AREA_RECT.x + 10, SLOT_AREA_RECT.y + 6))
    for index, unit in enumerate(state.units):
        rect = _slot_rect(index)
        highlighted = (
            state.phase == "dragging" and rect.collidepoint(state.drag_pos or (0, 0))
        ) or index == state.cursor
        pygame.draw.rect(surface, _SLOT, rect, border_radius=4)
        pygame.draw.rect(surface, _OK if highlighted else (56, 60, 70), rect, 2 if highlighted else 1, border_radius=4)
        surface.blit(font.render(unit.id, True, _TEXT), (rect.x + 10, rect.y + 6))
        pilot_name = unit.pilot.name if unit.pilot is not None else "(empty)"
        surface.blit(font.render(f"pilot: {pilot_name}", True, _DIM), (rect.x + 10, rect.y + 30))
        surface.blit(font.render(f"hull {int(unit.hull)}/{unit.max_hull}", True, _DIM), (rect.x + 10, rect.y + 50))

    # 底部：错误行/提示
    pygame.draw.rect(surface, _PANEL, FOOTER_RECT, border_radius=4)
    if state.error_frames > 0:
        state.error_frames -= 1
        surface.blit(font.render(state.error_line or "", True, (220, 60, 60)), (FOOTER_RECT.x + 10, FOOTER_RECT.y + 12))
    elif state.phase == "dragging" and state.drag_pilot is not None:
        surface.blit(
            font.render(f"carrying: {state.drag_pilot.name} — drop on a slot to swap", True, _DRAG),
            (FOOTER_RECT.x + 10, FOOTER_RECT.y + 12),
        )
    else:
        surface.blit(
            font.render(
                "Cards show 3 skills x 5 ranks (warrior.h)  |  dual counts live from Pilot.skill_stats", True, _DIM
            ),
            (FOOTER_RECT.x + 10, FOOTER_RECT.y + 12),
        )

    # 拖拽幽灵（跟随光标的简化卡）
    if state.phase == "dragging" and state.drag_pilot is not None and state.drag_pos is not None:
        ghost = pygame.Rect(state.drag_pos[0] - 60, state.drag_pos[1] - 14, 120, 28)
        pygame.draw.rect(surface, _DRAG, ghost, border_radius=4)
        surface.blit(font.render(state.drag_pilot.name, True, _BG), (ghost.x + 8, ghost.y + 7))
