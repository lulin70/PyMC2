"""G3 编队栏（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G3）。

HUD 底栏左侧 1-9 槽位：槽号 + 存活/成员数（数据驱动——game.formations 每
帧重绘；Ctrl+数字建队 / 数字召回既有键位不变）。"""

from __future__ import annotations

import pygame

from pymc2.presentation.main_menu import _menu_font

_SLOT_BG = (18, 26, 34)
_SLOT_BORDER_ALIVE = (90, 180, 110)
_SLOT_BORDER_DEAD = (110, 110, 110)
_TEXT_COLOR = (220, 224, 232)
_SLOT_W, _SLOT_H, _SLOT_GAP = 64, 30, 10


def draw_force_group_bar(surface: pygame.Surface, formations: dict[int, list[str]], service: object) -> None:
    """编队槽位绘制（1-9 序）：无存活成员灰显（全灭编队目视可辨）。"""
    if not formations:
        return
    x = 12
    y = surface.get_height() - _SLOT_H - 34  # 底栏提示条上方
    font = _menu_font(14, bold=True)
    for index in sorted(formations):
        member_ids = formations[index]
        get = getattr(service, "get", None)
        alive = sum(1 for uid in member_ids if get is not None and (unit := get(uid)) is not None and unit.alive)
        border = _SLOT_BORDER_ALIVE if alive > 0 else _SLOT_BORDER_DEAD
        rect = pygame.Rect(x, y, _SLOT_W, _SLOT_H)
        pygame.draw.rect(surface, _SLOT_BG, rect, border_radius=4)
        pygame.draw.rect(surface, border, rect, 1, border_radius=4)
        label = font.render(f"{index}  {alive}/{len(member_ids)}", True, _TEXT_COLOR)
        surface.blit(label, label.get_rect(center=rect.center))
        x += _SLOT_W + _SLOT_GAP
