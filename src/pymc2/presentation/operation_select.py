"""Operation 选择屏（B2）：战役组内多任务作战线选择。

官方直源：MissionSelectionScreen.cpp:236-310 begin（组内未完成任务 → 按钮
MSG_FIRST_MISSION+i，未完成可用，当前任务预选）+ :335-380 handleMessage
（点击任务按钮 → setMission 起跑）；Operation 屏底图 = 组段 OperationFile.fit
（LogisticsMissionInfo.cpp:168-172，按钮段 = 组内任务序）。

双路径：官方布局在场 → 位图铺底 + 官方按钮几何接管命中（文案本地叠加）；
None → 程序化面板（demo / 无资产回退，风格同任务选择屏）。无资产 → 不进屏
（demo 单指针逐字节回退红线在 main.py 组合根把持）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pygame

from pymc2.presentation.main_menu import (
    _HINT_COLOR,
    _ITEM_COLOR,
    _PANEL_BORDER,
    _PANEL_COLOR,
    _SELECTED_COLOR,
    _TITLE_COLOR,
    OFFICIAL_MISSION_LIST_RECT,
    _menu_font,
    mission_list_step,
)

if TYPE_CHECKING:
    from pymc2.infrastructure.mc2_assets import ButtonLayout

OPERATION_BACK = -99  # ESC 语义（main_menu.MissionSelectState _BACK 同口径——调用方自动选首可选）


@dataclass
class OperationSelectState:
    """作战线选择纯逻辑：可选任务标题序列（组内未完成且未隐藏），↑↓/点击选择、
    RETURN 起跑、ESC → OPERATION_BACK（调用方自动选首可选任务——官方续关语义）。"""

    titles: tuple[str, ...]
    selected: int = 0
    _button_rects: list[pygame.Rect] = field(default_factory=list)  # 逐帧绘制时登记官方按钮命中区

    def move(self, delta: int) -> None:
        if self.titles:
            self.selected = (self.selected + delta) % len(self.titles)

    def handle(self, event: pygame.event.Event, origin: tuple[int, int], step: int, width: int = 480) -> int | None:
        """事件 → 选择结果：>=0 可选任务序号（titles 下标）；OPERATION_BACK = ESC；None 未消费。"""
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self.move(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self.move(1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                return self.selected
            elif event.key == pygame.K_ESCAPE:
                return OPERATION_BACK
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for index, rect in enumerate(self._button_rects):  # 官方按钮几何接管（MSG_FIRST_MISSION+i 直源）
                if rect.collidepoint(event.pos):
                    self.selected = index
                    return index
            row = self._row_at(event.pos, origin, step, width)
            if row is not None:
                self.selected = row
                return row
        elif event.type == pygame.MOUSEMOTION:
            row = self._row_at(event.pos, origin, step, width)
            if row is not None:
                self.selected = row
        return None

    def _row_at(self, pos: tuple[int, int], origin: tuple[int, int], step: int, width: int = 480) -> int | None:
        x, y = pos
        ox, oy = origin
        if not ox <= x < ox + width:
            return None
        for index in range(len(self.titles)):
            if oy + index * step <= y < oy + (index + 1) * step:
                return index
        return None


def draw_operation_select(
    surface: pygame.Surface,
    select: OperationSelectState,
    layout: ButtonLayout | None = None,
    offset: tuple[int, int] = (0, 0),
    base_layout: ButtonLayout | None = None,
) -> tuple[int, int]:
    """Operation 选择屏绘制（B2 官方合成口径）：CM 战役地图底图（MCL_CM_Layout，
    MissionSelectionScreen 官方屏 = 基础布局 + 组 OperationFile 覆盖层）+ 行星
    覆盖层 + 地图标记（Button{i} = 可选任务 i，MSG_FIRST_MISSION+i 直源）+ 任务
    列表叠进 CMRect3 官方地图区；base_layout/layout 皆 None → 程序化面板逐字节
    风格。返回列表命中区 origin（官方模式 = CMRect3 屏区左上）。"""
    select._button_rects = []
    if layout is not None:
        return _draw_official_operation(surface, select, layout, offset, base_layout)
    return _draw_programmatic_operation(surface, select)


def _draw_official_operation(
    surface: pygame.Surface,
    select: OperationSelectState,
    layout: ButtonLayout,
    offset: tuple[int, int],
    base_layout: ButtonLayout | None,
) -> tuple[int, int]:
    """官方作战线屏：CM 底图 + Operation 覆盖层铺底 + Button{i} 序号标记 +
    命中区登记 + CMRect3 任务列表（标题完整呈现——标记按钮小，名称走列表）。"""
    surface.fill((0, 0, 0))  # 官方拼贴不满窗——清屏防旧帧残留
    ox, oy = offset
    for base in (base_layout, layout):
        if base is None:
            continue
        for piece in base.pieces:
            surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    font_marker = _menu_font(18, bold=True)
    for index, _title in enumerate(select.titles):
        marker_piece = next((p for p in layout.pieces if p.name == f"Button{index}"), None)
        if marker_piece is None:
            continue
        rect = pygame.Rect(
            marker_piece.dest[0] + ox,
            marker_piece.dest[1] + oy,
            marker_piece.surface.get_width(),
            marker_piece.surface.get_height(),
        )
        select._button_rects.append(rect)
        color = _SELECTED_COLOR if index == select.selected else _ITEM_COLOR
        marker = font_marker.render(str(index + 1), True, color)
        surface.blit(marker, marker.get_rect(midbottom=(rect.centerx, rect.top - 2)))
    # 任务列表叠进官方地图区（CMRect3 直源——V5c 任务选择同位；标题完整）
    list_rect = OFFICIAL_MISSION_LIST_RECT.move(ox, oy)
    font_item = _menu_font(20)
    step = mission_list_step(len(select.titles))
    for index, mission_title in enumerate(select.titles):
        color = _SELECTED_COLOR if index == select.selected else _ITEM_COLOR
        text = font_item.render(("> " if index == select.selected else "  ") + mission_title, True, color)
        surface.blit(text, (list_rect.x + 8, list_rect.y + 4 + index * step))
    hint = _menu_font(16).render("点击地图标记 / 列表选择  RETURN 起跑  ESC 自动选线", True, _HINT_COLOR)
    surface.blit(hint, (12, surface.get_size()[1] - 26))
    return (list_rect.x, list_rect.y)


def _draw_programmatic_operation(surface: pygame.Surface, select: OperationSelectState) -> tuple[int, int]:
    """程序化作战线面板（demo / 无资产回退——风格同任务选择屏）。"""
    surface.fill((8, 10, 14))
    width, height = surface.get_size()
    panel_w = 560
    panel_h = 120 + len(select.titles) * 36
    px, py = (width - panel_w) // 2, max(24, (height - panel_h) // 2)
    pygame.draw.rect(surface, _PANEL_COLOR, (px, py, panel_w, panel_h), border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, (px, py, panel_w, panel_h), width=2, border_radius=8)
    font_title = _menu_font(28, bold=True)
    font_item = _menu_font(24)
    title = font_title.render("选择作战线（Operation）", True, _TITLE_COLOR)
    surface.blit(title, (width // 2 - title.get_width() // 2, py + 20))
    origin = (px + 40, py + 70)
    for index, mission_title in enumerate(select.titles):
        color = _SELECTED_COLOR if index == select.selected else _ITEM_COLOR
        text = font_item.render(("> " if index == select.selected else "  ") + mission_title, True, color)
        surface.blit(text, (origin[0], origin[1] + index * 36))
    hint = _menu_font(18).render("↑/W ↓/S 选择  RETURN 起跑  ESC 自动选线", True, _HINT_COLOR)
    surface.blit(hint, (width // 2 - hint.get_width() // 2, py + panel_h - 28))
    return origin
