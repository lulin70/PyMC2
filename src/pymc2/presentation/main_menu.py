"""F-A 战役菜单（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-A）——官方菜单语义 MVP。

MC2 源码对照（2026-12-17 实证）：MainMenu.cpp（849 行）= SplashIntro + MainMenu
（LogisticsScreen 基类派生），按钮语义 = New Campaign（LogisticsData::
startNewCampaign）/ Load Game（LogisticsSaveDialog）/ Multiplayer / Options /
Exit；任务选择 = MissionSelectionScreen.cpp（操作图 + 任务列表 +
missionDescriptionListBox）。UI fit（mainscreen.fit / mcl_choosecampaign.fit /
MCL_CM_Op*.fit）官方资源在库——布局对齐留待后续波（V3 buttonlayout 先例），
本波为程序化 MVP：**新战役 → 任务选择（战役链任务列表）→ 首关简报**；
**读档** = 恢复战役指针（mission_index/RP/名册，从存档任务重开该关——战局内
I 键快读仍走 _quickload 全量恢复，两路分工）；**退出**。Multiplayer/Options
超出单机复刻范围留痕。

纯逻辑状态（MainMenuState/MissionSelectState）与绘制分离（briefing.py 先例）：
handle() 事件传参无全局读取——可单测；_run_main_menu 独立事件循环
（_show_settlement 先例——不动 handle_event/run_frame 存量路由，1414 存量
零扰动）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from collections.abc import Sequence

MENU_TITLE = "MechCommander 2 — PyMC2"
MENU_ITEMS = (
    "新战役",
    "读档",
    "选项",
    "退出",
)  # 官方 New Campaign/Load Game/Options/Exit 语义（Multiplayer 超出单机复刻范围留痕）
_BACK = -1  # 任务选择 ESC 返回主菜单哨兵

_PANEL_COLOR = (16, 24, 32)
_PANEL_BORDER = (90, 130, 170)
_TITLE_COLOR = (230, 220, 180)
_ITEM_COLOR = (200, 200, 200)
_SELECTED_COLOR = (255, 210, 80)
_HINT_COLOR = (140, 150, 160)
# CJK 字形：SysFont 缺省字体无中文字形（方框）——mac/Win/Linux 常见中文字体
# 逐级回退（pygame.font.SysFont 逗号分隔名链）。
_CJK_FONTS = "PingFang SC, Hiragino Sans GB, STHeiti, Microsoft YaHei, Noto Sans CJK SC, WenQuanYi Micro Hei"


def _menu_font(size: int, bold: bool = False) -> pygame.font.Font:
    return pygame.font.SysFont(_CJK_FONTS, size, bold=bold)


@dataclass
class MainMenuState:
    """主菜单纯逻辑：↑↓ 移动、RETURN 激活、ESC 退出、鼠标点击/悬停。"""

    selected: int = 0

    def move(self, delta: int) -> None:
        self.selected = (self.selected + delta) % len(MENU_ITEMS)

    def activate(self) -> str:
        """RETURN → 菜单项语义（"campaign" | "load" | "options" | "quit"）。"""
        return ("campaign", "load", "options", "quit")[self.selected]

    def item_at(self, pos: tuple[int, int], origin: tuple[int, int], step: int) -> int | None:
        """鼠标命中菜单项序号（未命中 None）。"""
        x, y = pos
        ox, oy = origin
        if not ox <= x < ox + 160:
            return None
        for index in range(len(MENU_ITEMS)):
            if oy + index * step <= y < oy + (index + 1) * step:
                return index
        return None

    def handle(self, event: pygame.event.Event, origin: tuple[int, int], step: int) -> str | None:
        """事件 → 动作（None = 未消费）。"""
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self.move(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self.move(1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                return self.activate()
            elif event.key == pygame.K_ESCAPE:
                return "quit"
        elif event.type == pygame.MOUSEMOTION:
            hover = self.item_at(event.pos, origin, step)
            if hover is not None:
                self.selected = hover
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            click = self.item_at(event.pos, origin, step)
            if click is not None:
                self.selected = click
                return self.activate()
        return None


@dataclass
class MissionSelectState:
    """任务选择纯逻辑（MissionSelectionScreen 语义 MVP）：战役链任务列表，
    ↑↓/点击选择、RETURN 开始、ESC 返回主菜单（_BACK）。"""

    titles: tuple[str, ...]
    selected: int = 0
    _click_rows: dict[int, int] = field(default_factory=dict)  # 逐帧绘制时登记命中行

    def move(self, delta: int) -> None:
        self.selected = (self.selected + delta) % len(self.titles)

    def handle(self, event: pygame.event.Event, origin: tuple[int, int], step: int) -> int | None:
        """事件 → 选择结果：>=0 任务序号；_BACK 返回主菜单；None 未消费。"""
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self.move(-1)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self.move(1)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                return self.selected
            elif event.key == pygame.K_ESCAPE:
                return _BACK
        elif event.type == pygame.MOUSEMOTION:
            row = self._row_at(event.pos, origin, step)
            if row is not None:
                self.selected = row
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            row = self._row_at(event.pos, origin, step)
            if row is not None:
                self.selected = row
                return row
        return None

    def _row_at(self, pos: tuple[int, int], origin: tuple[int, int], step: int) -> int | None:
        x, y = pos
        ox, oy = origin
        if not ox <= x < ox + 480:
            return None
        for index in range(len(self.titles)):
            if oy + index * step <= y < oy + (index + 1) * step:
                return index
        return None


def draw_main_menu(surface: pygame.Surface, menu: MainMenuState) -> tuple[int, int]:
    """程序化主菜单（官方 mainscreen.fit 元素布局对齐留后续波——模块头留痕）。
    返回菜单项命中区 origin（handle 消费方同参传入）。"""
    surface.fill((8, 10, 14))
    width, height = surface.get_size()
    panel_w, panel_h = 360, 240
    px, py = (width - panel_w) // 2, (height - panel_h) // 2
    pygame.draw.rect(surface, _PANEL_COLOR, (px, py, panel_w, panel_h), border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, (px, py, panel_w, panel_h), width=2, border_radius=8)
    font_title = _menu_font(30, bold=True)
    font_item = _menu_font(26)
    font_hint = _menu_font(18)
    title = font_title.render(MENU_TITLE, True, _TITLE_COLOR)
    surface.blit(title, (width // 2 - title.get_width() // 2, py + 24))
    origin = (width // 2 - 80, py + 80)
    step = 40
    for index, label in enumerate(MENU_ITEMS):
        color = _SELECTED_COLOR if index == menu.selected else _ITEM_COLOR
        text = font_item.render(("> " if index == menu.selected else "  ") + label, True, color)
        surface.blit(text, (origin[0], origin[1] + index * step))
    hint = font_hint.render("↑/W ↓/S 选择  RETURN 确认  ESC 退出", True, _HINT_COLOR)
    surface.blit(hint, (width // 2 - hint.get_width() // 2, py + panel_h - 32))
    return origin


def draw_mission_select(surface: pygame.Surface, select: MissionSelectState) -> tuple[int, int]:
    """程序化任务选择列表（官方操作图 fit 布局对齐留后续波）。返回命中区 origin。"""
    surface.fill((8, 10, 14))
    width, height = surface.get_size()
    panel_w = 560
    panel_h = 120 + len(select.titles) * 36
    px, py = (width - panel_w) // 2, max(24, (height - panel_h) // 2)
    pygame.draw.rect(surface, _PANEL_COLOR, (px, py, panel_w, panel_h), border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, (px, py, panel_w, panel_h), width=2, border_radius=8)
    font_title = _menu_font(28, bold=True)
    font_item = _menu_font(24)
    font_hint = _menu_font(18)
    title = font_title.render("选择任务（MissionSelection）", True, _TITLE_COLOR)
    surface.blit(title, (width // 2 - title.get_width() // 2, py + 20))
    origin = (px + 40, py + 70)
    step = 36
    for index, mission_title in enumerate(select.titles):
        color = _SELECTED_COLOR if index == select.selected else _ITEM_COLOR
        text = font_item.render(("> " if index == select.selected else "  ") + mission_title, True, color)
        surface.blit(text, (origin[0], origin[1] + index * step))
    hint = font_hint.render("↑/W ↓/S 选择  RETURN 开始  ESC 返回", True, _HINT_COLOR)
    surface.blit(hint, (width // 2 - hint.get_width() // 2, py + panel_h - 28))
    return origin


def mission_titles(missions: Sequence[object]) -> tuple[str, ...]:
    """MissionDef 序列 → 选择列表标题（f"{index+1}. {title}"）。"""
    return tuple(f"{i + 1}. {getattr(m, 'title', str(m))}" for i, m in enumerate(missions))
