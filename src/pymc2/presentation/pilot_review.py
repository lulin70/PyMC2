"""驾驶员检阅屏（W17）：战后 PilotReview（官方 MissionResults 结算流第二屏）。

官方直源：MissionResults.cpp:71-91 打捞屏后 PilotReviewScreen（同
MCUI_MR_Layout.fit 双屏序）+ PilotReviewScreen.cpp:125-126 LogisticsScreen
::init 四前缀族（PilotReviewStatic/Text/Rect/Button）+ :138 pilotListBox.init
(rects[0]) + DeadPilotListItem.cpp:375-381 KIA 框（PilotReviewKIABox/
KIAPilotNameText/KIAKillsText 语义）+ :228 bJustPromoted 禁 DONE（晋级门）。

条目模型映射留痕：官方列表项 = ActivePilotListItem（任务数/击杀数/晋级态）
+ DeadPilotListItem（阵亡框）。本引擎任务数未入 Pilot 模型（kills/rank 在册
——任务数留痕后续）；晋级 = gunnery_rank 派生展示口径（promotePilot 显式
晋级留痕——无技能选择系统，SkillTypeIcon/SkillMeter 件随 fit 在册未消费）。

双路径：官方布局在场 → MCUI_MR_Layout 铺底 + Rect0 列表行（存活/KIA 分行
式）+ DONE 按钮叠加；None → 程序化面板（风格同打捞屏）。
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

PILOT_REVIEW_CONFIRM = "confirm"  # DONE / RETURN / ESC（官方按钮语义）

# KIA 阵亡行配色（官方 KIABox color 0xff981500 深红语义族）
_FALLBACK_KIA = (172, 60, 44)


@dataclass
class PilotReviewEntry:
    """检阅列表项：驾驶员名 / 击杀数 / rank 徽标文案 / 阵亡态（KIA 行）。"""

    name: str
    kills: int
    rank_label: str
    dead: bool = False
    mech_id: str = ""


@dataclass
class PilotReviewState:
    """检阅屏纯逻辑：条目序（官方 = roster 序）+ 选择态 + 确认收口。"""

    entries: list[PilotReviewEntry]
    selected: int = 0
    _row_rects: list[pygame.Rect] = field(default_factory=list)

    def move(self, delta: int) -> None:
        if self.entries:
            self.selected = (self.selected + delta) % len(self.entries)

    def handle(self, event: pygame.event.Event, origin: tuple[int, int], step: int, width: int = 480) -> str | None:
        """事件 → 结果：PILOT_REVIEW_CONFIRM 确认收口；None 未消费。"""
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self.move(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self.move(1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_ESCAPE):
                return PILOT_REVIEW_CONFIRM
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for index, rect in enumerate(self._row_rects):
                if rect.collidepoint(event.pos):
                    self.selected = index
                    return None
            row = self._row_at(event.pos, origin, step, width)
            if row is not None:
                self.selected = row
        return None

    def _row_at(self, pos: tuple[int, int], origin: tuple[int, int], step: int, width: int = 480) -> int | None:
        x, y = pos
        ox, oy = origin
        if not ox <= x < ox + width:
            return None
        for index in range(len(self.entries)):
            if oy + index * step <= y < oy + (index + 1) * step:
                return index
        return None


def draw_pilot_review_screen(
    surface: pygame.Surface,
    state: PilotReviewState,
    layout: ButtonLayout | None = None,
    list_rect: pygame.Rect | None = None,
    offset: tuple[int, int] = (0, 0),
) -> tuple[int, int]:
    """检阅屏绘制（W17 双路径）：官方铺底 + Rect0 列表行（存活/KIA 分行式）
    + DONE 叠加；布局/列表区缺 → 程序化面板。返回列表命中区 origin。"""
    state._row_rects = []
    if layout is not None:
        return _draw_official_review(surface, state, layout, list_rect, offset)
    return _draw_programmatic_review(surface, state)


def _draw_official_review(
    surface: pygame.Surface,
    state: PilotReviewState,
    layout: ButtonLayout,
    list_rect: pygame.Rect | None,
    offset: tuple[int, int],
) -> tuple[int, int]:
    """官方检阅屏：pieces 铺底 + 列表行（存活 = 名/击杀/rank；阵亡 = KIA 前缀）
    + DONE 按钮（PilotReviewButton0 @641,512 官方位）文案叠加。"""
    surface.fill((0, 0, 0))  # 官方拼贴不满窗——清屏防旧帧残留（打捞屏同口径）
    ox, oy = offset
    for piece in layout.pieces:
        surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    if list_rect is None:
        list_rect = pygame.Rect(29, 75, 557, 494)  # PilotReviewRect0 官方缺省直源（fit 缺键回退）
    rect = list_rect.move(ox, oy)
    font_item = _menu_font(18)
    step = max(28, min(44, rect.h // max(1, len(state.entries))))
    for index, entry in enumerate(state.entries):
        color = _SELECTED_COLOR if index == state.selected else (_FALLBACK_KIA if entry.dead else _ITEM_COLOR)
        if entry.dead:
            text = font_item.render(f"KIA  {entry.name}  {entry.kills} kills", True, color)
        else:
            text = font_item.render(f"{entry.name}  {entry.kills} kills  {entry.rank_label}", True, color)
        surface.blit(text, (rect.x + 8, rect.y + 6 + index * step))
        state._row_rects.append(pygame.Rect(rect.x, rect.y + index * step, rect.w, step))
    done_piece = next((p for p in layout.pieces if p.name == "PilotReviewButton0"), None)
    if done_piece is not None:
        font_done = _menu_font(18, bold=True)
        done_text = font_done.render("完成", True, _ITEM_COLOR)
        center = (
            done_piece.dest[0] + ox + done_piece.surface.get_width() // 2,
            done_piece.dest[1] + oy + done_piece.surface.get_height() // 2,
        )
        surface.blit(done_text, done_text.get_rect(center=center))
    hint = _menu_font(16).render("驾驶员战报检阅  RETURN/ESC/DONE 继续", True, _HINT_COLOR)
    surface.blit(hint, (12, surface.get_size()[1] - 26))
    return (rect.x, rect.y)


def _draw_programmatic_review(surface: pygame.Surface, state: PilotReviewState) -> tuple[int, int]:
    """程序化检阅面板（无官方布局回退——风格同打捞屏）。"""
    surface.fill((8, 10, 14))
    width, height = surface.get_size()
    panel_w = 560
    panel_h = 140 + len(state.entries) * 36
    px, py = (width - panel_w) // 2, max(24, (height - panel_h) // 2)
    pygame.draw.rect(surface, _PANEL_COLOR, (px, py, panel_w, panel_h), border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, (px, py, panel_w, panel_h), width=2, border_radius=8)
    font_title = _menu_font(26, bold=True)
    font_item = _menu_font(22)
    title = font_title.render("驾驶员战报（Pilot Review）", True, _TITLE_COLOR)
    surface.blit(title, (width // 2 - title.get_width() // 2, py + 18))
    origin = (px + 40, py + 64)
    for index, entry in enumerate(state.entries):
        color = _SELECTED_COLOR if index == state.selected else (_FALLBACK_KIA if entry.dead else _ITEM_COLOR)
        if entry.dead:
            text = font_item.render(f"KIA  {entry.name}  {entry.kills} kills", True, color)
        else:
            text = font_item.render(f"{entry.name}  {entry.kills} kills  {entry.rank_label}", True, color)
        surface.blit(text, (origin[0], origin[1] + index * 36))
        state._row_rects.append(pygame.Rect(origin[0], origin[1] + index * 36, panel_w - 80, 36))
    hint = _menu_font(16).render("RETURN/ESC/DONE 继续", True, _HINT_COLOR)
    surface.blit(hint, (width // 2 - hint.get_width() // 2, py + panel_h - 30))
    return origin
