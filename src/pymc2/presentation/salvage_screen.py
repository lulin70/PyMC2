"""打捞屏（B3）：战后打捞选择权（SalvageMechScreen 官方语义）。

官方直源：SalvageMechArea.cpp:129-207 SalvageMechScreen::init（SalvageArea
前缀族 + SalvageAreaRect3 列表区 + 入场动画）+ :217-235 handleMessage（按钮
101 = DONE → 下一屏）+ update（C-Bills 读数差额跟踪）+ MCUI_MR_Layout.fit
SalvageAreaText1「Check the mechs you wish to salvage...」勾选语义。

双路径：官方布局在场 → MCUI_MR_Layout 位图铺底 + Rect3 列表行勾选（CBills
读数 @Rect14 官方位）+ DONE 按钮叠加；None → 程序化面板（风格同任务选择屏）。
无资产 → 不进屏（demo 自动全收逐字节回退红线在 main.py 组合根把持）。

模型映射留痕：官方列表 = 「disabled 且未摧毁且非 2 级移动」（运输机排除）；
本引擎无 disabled 态，打捞选择对象映射为已摧毁敌方单位（salvage_service 折算
口径）——资格规则差异随引擎模型留痕。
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
    _menu_font,
)

if TYPE_CHECKING:
    from pymc2.infrastructure.mc2_assets import ButtonLayout

SALVAGE_CONFIRM = "confirm"  # DONE / RETURN / ESC（官方按钮 101 语义）


@dataclass
class SalvageItem:
    """打捞列表项：单位 id / 显示名 / 折算值（C-Bills 口径展示单点）。"""

    unit_id: str
    title: str
    value: int


@dataclass
class SalvageMechState:
    """打捞选择纯逻辑：勾选集合（缺省全不勾——回收选择权真实语义）+ CBills 读数。"""

    items: list[SalvageItem]
    cbills: int  # 入屏时结余（读数基线——官方 update 差额跟踪直源）
    checked: set[str] = field(default_factory=set)
    selected: int = 0
    cbills_label: str = "C-Bills"  # 2.32 货币命名单点注入（展示层）
    _row_rects: list[pygame.Rect] = field(default_factory=list)  # 逐帧绘制时登记列表行命中区

    @property
    def checked_value(self) -> int:
        """勾选项折算合计（CBills 读数差额——勾选即应得）。"""
        return sum(item.value for item in self.items if item.unit_id in self.checked)

    def move(self, delta: int) -> None:
        if self.items:
            self.selected = (self.selected + delta) % len(self.items)

    def toggle(self, index: int) -> None:
        unit_id = self.items[index].unit_id
        if unit_id in self.checked:
            self.checked.discard(unit_id)
        else:
            self.checked.add(unit_id)

    def handle(
        self, event: pygame.event.Event, origin: tuple[int, int], step: int, width: int = 480
    ) -> tuple[str, int] | str | None:
        """事件 → 结果：("toggle", 行号) 勾选切换；SALVAGE_CONFIRM 确认收口；
        None 未消费。"""
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self.move(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self.move(1)
            elif event.key == pygame.K_SPACE:
                self.toggle(self.selected)
                return ("toggle", self.selected)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_ESCAPE):
                return SALVAGE_CONFIRM
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for index, rect in enumerate(self._row_rects):  # 官方列表行命中（勾选切换）
                if rect.collidepoint(event.pos):
                    self.selected = index
                    self.toggle(index)
                    return ("toggle", index)
            row = self._row_at(event.pos, origin, step, width)
            if row is not None:
                self.selected = row
                self.toggle(row)
                return ("toggle", row)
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
        for index in range(len(self.items)):
            if oy + index * step <= y < oy + (index + 1) * step:
                return index
        return None


def draw_salvage_screen(
    surface: pygame.Surface,
    state: SalvageMechState,
    layout: ButtonLayout | None = None,
    list_rect: pygame.Rect | None = None,
    offset: tuple[int, int] = (0, 0),
) -> tuple[int, int]:
    """打捞屏绘制（B3 双路径）：官方 MCUI_MR_Layout 铺底 + Rect3 列表勾选 +
    CBills 读数 @Rect14 官方位 + DONE 文案叠加；布局/列表区缺 → 程序化面板。
    返回列表命中区 origin。"""
    state._row_rects = []
    if layout is not None:
        return _draw_official_salvage(surface, state, layout, list_rect, offset)
    return _draw_programmatic_salvage(surface, state)


def _draw_official_salvage(
    surface: pygame.Surface,
    state: SalvageMechState,
    layout: ButtonLayout,
    list_rect: pygame.Rect | None,
    offset: tuple[int, int],
) -> tuple[int, int]:
    """官方打捞屏：MCUI_MR_Layout pieces 铺底 + 列表行（勾选框 + 名称 + 折算值）
    + CBills 读数（Rect14 官方位，勾选差额实时）+ DONE 叠加。"""
    surface.fill((0, 0, 0))  # 官方拼贴不满窗——清屏防旧帧残留
    ox, oy = offset
    for piece in layout.pieces:
        surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    if list_rect is None:
        list_rect = pygame.Rect(29, 95, 332, 395)  # Rect3 官方缺省直源（fit 缺键回退）
    rect = list_rect.move(ox, oy)
    font_item = _menu_font(18)
    step = max(28, min(44, rect.h // max(1, len(state.items))))
    for index, item in enumerate(state.items):
        checked = item.unit_id in state.checked
        color = _SELECTED_COLOR if index == state.selected else _ITEM_COLOR
        text = font_item.render(
            (f"[x] {item.title}  +{item.value}" if checked else f"[ ] {item.title}  +{item.value}"),
            True,
            color,
        )
        surface.blit(text, (rect.x + 8, rect.y + 6 + index * step))
        state._row_rects.append(pygame.Rect(rect.x, rect.y + index * step, rect.w, step))
    # CBills 读数 @Rect14（XLocation 610 / YLocation 10 / 146×38 官方位直源；
    # 文字右移避开官方 CBillsIcon 图标件）
    font_readout = _menu_font(20, bold=True)
    total = state.cbills + state.checked_value
    readout = font_readout.render(f"{state.cbills_label} {total}（+{state.checked_value}）", True, _ITEM_COLOR)
    surface.blit(readout, (645 + ox, 14 + oy))
    # DONE 按钮（SalvageAreaButton0 官方像素位——前缀直通命名）本地文案叠加
    done_piece = next((p for p in layout.pieces if p.name == "SalvageAreaButton0"), None)
    if done_piece is not None:
        font_done = _menu_font(18, bold=True)
        done_text = font_done.render("完成", True, _ITEM_COLOR)
        center = (
            done_piece.dest[0] + ox + done_piece.surface.get_width() // 2,
            done_piece.dest[1] + oy + done_piece.surface.get_height() // 2,
        )
        surface.blit(done_text, done_text.get_rect(center=center))
    hint = _menu_font(16).render(
        "勾选要打捞的残骸（SPACE/点击切换）  RETURN/ESC 收口  未勾选残骸遗弃战场",
        True,
        _HINT_COLOR,
    )
    surface.blit(hint, (12, surface.get_size()[1] - 26))
    return (rect.x, rect.y)


def _draw_programmatic_salvage(surface: pygame.Surface, state: SalvageMechState) -> tuple[int, int]:
    """程序化打捞面板（无官方布局回退——风格同任务选择屏）。"""
    surface.fill((8, 10, 14))
    width, height = surface.get_size()
    panel_w = 560
    panel_h = 140 + len(state.items) * 36
    px, py = (width - panel_w) // 2, max(24, (height - panel_h) // 2)
    pygame.draw.rect(surface, _PANEL_COLOR, (px, py, panel_w, panel_h), border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, (px, py, panel_w, panel_h), width=2, border_radius=8)
    font_title = _menu_font(26, bold=True)
    font_item = _menu_font(22)
    title = font_title.render("战损打捞（Salvage）", True, _TITLE_COLOR)
    surface.blit(title, (width // 2 - title.get_width() // 2, py + 18))
    origin = (px + 40, py + 64)
    for index, item in enumerate(state.items):
        checked = item.unit_id in state.checked
        color = _SELECTED_COLOR if index == state.selected else _ITEM_COLOR
        mark = "[x]" if checked else "[ ]"
        text = font_item.render(f"{mark} {item.title}  +{item.value}", True, color)
        surface.blit(text, (origin[0], origin[1] + index * 36))
    readout = font_item.render(
        f"{state.cbills_label} {state.cbills + state.checked_value}（+{state.checked_value}）",
        True,
        _ITEM_COLOR,
    )
    surface.blit(readout, (px + 40, py + panel_h - 60))
    hint = _menu_font(16).render("SPACE/点击 勾选  RETURN/ESC 收口", True, _HINT_COLOR)
    surface.blit(hint, (width // 2 - hint.get_width() // 2, py + panel_h - 30))
    return origin
