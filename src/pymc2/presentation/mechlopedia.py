"""G3 机甲百科（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G3）。

P 键屏（screen_state="mechlopedia"，复用 roster 拦截路由模式）：左侧名册
选择 + 右侧战机体卡（id/阵营/类别/hull/武器/驾驶员——实体数据直源，
Data/Objects fit 缺失走实体回退口径）。"""

from __future__ import annotations

import pygame

from pymc2.domain.entities.mech import Mech
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.vehicle import Vehicle
from pymc2.presentation.main_menu import _menu_font

_PANEL_BG = (14, 20, 28)
_PANEL_BORDER = (100, 130, 170)
_TITLE_COLOR = (230, 220, 180)
_LIST_COLOR = (200, 206, 216)
_LIST_SELECTED = (255, 210, 80)
_LABEL_COLOR = (140, 170, 200)
_TEXT_COLOR = (215, 220, 230)


def _kind_label(unit: object) -> str:
    if isinstance(unit, Mech):
        return "机甲"
    if isinstance(unit, Vehicle):
        return "载具"
    if isinstance(unit, Turret):
        return "炮塔"
    return "单位"


class MechlopediaState:
    """名册选择状态机：units 按入册序；↑↓ 移动（环绕）。"""

    def __init__(self, units: list[object]) -> None:
        self.units = units
        self.selected = 0

    def move(self, delta: int) -> None:
        if self.units:
            self.selected = (self.selected + delta) % len(self.units)

    @property
    def unit(self) -> object | None:
        return self.units[self.selected] if self.units else None


def handle_mechlopedia_event(state: MechlopediaState, event: pygame.event.Event) -> bool:
    """名册事件消费（True = 已消费）：UP/DOWN/W/S 移动（进入/退出由 battle 路由）。"""
    if event.type != pygame.KEYDOWN:
        return False
    if event.key in (pygame.K_UP, pygame.K_w):
        state.move(-1)
        return True
    if event.key in (pygame.K_DOWN, pygame.K_s):
        state.move(1)
        return True
    return False


def draw_mechlopedia(
    surface: pygame.Surface,
    state: MechlopediaState,
    layout: object | None = None,
    list_rect: pygame.Rect | None = None,
    offset: tuple[int, int] = (0, 0),
) -> None:
    """百科屏绘制（C3 位图化双路径）：官方 mcl_en.fit 铺底 + 名册叠进官方
    Rect0 列表区（Mechlopedia.cpp:67 listBox.init(rects[0]) 直源）+ 体卡叠加
    官方内容区；layout/list_rect 任一缺失 → 现状程序化面板逐字节不变（回退
    红线）。画布 800×600 → offset 居中（官方口径窗口映射）。"""
    if layout is None or list_rect is None:
        _draw_mechlopedia_procedural(surface, state)
        return
    ox, oy = offset
    surface.fill((0, 0, 0))  # 官方拼贴不满窗——清屏防跨屏文字残留
    for piece in layout.pieces:  # type: ignore[attr-defined]
        surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    font = _menu_font(15)
    for i, unit in enumerate(state.units):
        uid = str(getattr(unit, "id", "?"))
        color = _LIST_SELECTED if i == state.selected else _LIST_COLOR
        entry = font.render(f"{uid}  {_kind_label(unit)}", True, color)
        surface.blit(entry, (list_rect.x + ox + 10, list_rect.y + oy + 10 + i * 28))
    # 体卡叠加官方内容区（Rect0 右侧——官方 detail 区语义）。
    card_x = list_rect.x + ox + list_rect.w + 24
    card_w = 800 + ox - card_x - 30
    unit = state.unit
    if unit is None or card_w <= 0:
        return
    label_font = _menu_font(14)
    value_font = _menu_font(16)
    name_font = _menu_font(20, bold=True)

    def row(y: int, label: str, text: str) -> None:
        surface.blit(label_font.render(label, True, _LABEL_COLOR), (card_x, y))
        surface.blit(value_font.render(text, True, _TEXT_COLOR), (card_x + 140, y - 2))

    y = list_rect.y + oy + 16
    surface.blit(name_font.render(str(getattr(unit, "id", "?")), True, _TITLE_COLOR), (card_x, y))
    y += 40
    row(y, "类别", _kind_label(unit))
    y += 30
    faction = getattr(getattr(unit, "faction", None), "value", "?")
    row(y, "阵营", str(faction))
    y += 30
    hull = float(getattr(unit, "hull", 0.0))
    max_hull = float(getattr(unit, "max_hull", 1.0)) or 1.0
    row(y, "装甲", f"{hull:.0f} / {max_hull:.0f}")
    y += 26
    ratio = max(0.0, min(1.0, hull / max_hull))
    bar = pygame.Rect(card_x + 140, y + 2, 180, 8)
    pygame.draw.rect(surface, (50, 58, 70), bar)
    pygame.draw.rect(surface, (110, 200, 120), (bar.x, bar.y, round(bar.w * ratio), bar.h))
    y += 34
    weapon = getattr(unit, "weapon", None)
    if weapon is not None:
        row(y, "武器", str(getattr(weapon, "name", "?")))
        y += 30
        row(y, "伤害/射程", f"{getattr(weapon, 'damage', 0):.0f} / {getattr(weapon, 'range_px', 0):.0f}px")
        y += 30
    pilot = getattr(unit, "pilot", None)
    if pilot is not None:
        row(y, "驾驶员", f"{getattr(pilot, 'name', '?')}（射击 {getattr(pilot, 'gunnery_rank', 0):.1f}）")
        y += 30
    hint = _menu_font(13).render("↑↓ 选择 · ESC 返回", True, (120, 128, 140))
    surface.blit(hint, hint.get_rect(center=(400 + ox, 570 + oy)))


def _draw_mechlopedia_procedural(surface: pygame.Surface, state: MechlopediaState) -> None:
    """程序化百科屏（现状口径——官方件缺失回退，逐字节不变）。"""
    surface.fill((8, 12, 18))
    w, h = surface.get_size()
    title = _menu_font(24, bold=True).render("机体百科", True, _TITLE_COLOR)
    surface.blit(title, title.get_rect(center=(w // 2, 34)))
    # 左栏：名册
    list_rect = pygame.Rect(40, 70, 260, h - 120)
    pygame.draw.rect(surface, _PANEL_BG, list_rect, border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, list_rect, 2, border_radius=8)
    font = _menu_font(15)
    for i, unit in enumerate(state.units):
        uid = str(getattr(unit, "id", "?"))
        color = _LIST_SELECTED if i == state.selected else _LIST_COLOR
        entry = font.render(f"{uid}  {_kind_label(unit)}", True, color)
        surface.blit(entry, (list_rect.x + 16, list_rect.y + 14 + i * 28))
    # 右栏：体卡
    card_rect = pygame.Rect(list_rect.right + 24, 70, w - list_rect.right - 64, h - 120)
    pygame.draw.rect(surface, _PANEL_BG, card_rect, border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, card_rect, 2, border_radius=8)
    unit = state.unit
    if unit is None:
        return
    label_font = _menu_font(14)
    value_font = _menu_font(16)
    name_font = _menu_font(20, bold=True)

    def row(y: int, label: str, text: str) -> None:
        surface.blit(label_font.render(label, True, _LABEL_COLOR), (card_rect.x + 24, y))
        surface.blit(value_font.render(text, True, _TEXT_COLOR), (card_rect.x + 140, y - 2))

    y = card_rect.y + 20
    surface.blit(name_font.render(str(getattr(unit, "id", "?")), True, _TITLE_COLOR), (card_rect.x + 24, y))
    y += 40
    row(y, "类别", _kind_label(unit))
    y += 30
    faction = getattr(getattr(unit, "faction", None), "value", "?")
    row(y, "阵营", str(faction))
    y += 30
    hull = float(getattr(unit, "hull", 0.0))
    max_hull = float(getattr(unit, "max_hull", 1.0)) or 1.0
    row(y, "装甲", f"{hull:.0f} / {max_hull:.0f}")
    y += 26
    ratio = max(0.0, min(1.0, hull / max_hull))
    bar = pygame.Rect(card_rect.x + 140, y + 2, 180, 8)
    pygame.draw.rect(surface, (50, 58, 70), bar)
    pygame.draw.rect(surface, (110, 200, 120), (bar.x, bar.y, round(bar.w * ratio), bar.h))
    y += 34
    weapon = getattr(unit, "weapon", None)
    if weapon is not None:
        row(y, "武器", str(getattr(weapon, "name", "?")))
        y += 30
        row(y, "伤害/射程", f"{getattr(weapon, 'damage', 0):.0f} / {getattr(weapon, 'range_px', 0):.0f}px")
        y += 30
    pilot = getattr(unit, "pilot", None)
    if pilot is not None:
        row(y, "驾驶员", f"{getattr(pilot, 'name', '?')}（射击 {getattr(pilot, 'gunnery_rank', 0):.1f}）")
        y += 30
    hint = _menu_font(13).render("↑↓ 选择 · ESC 返回", True, (120, 128, 140))
    surface.blit(hint, hint.get_rect(center=(w // 2, h - 30)))
