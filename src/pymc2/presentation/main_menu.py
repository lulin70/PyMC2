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

V5b 官方位图化（mcl_mm.fit，MissionBegin.cpp:226 直源）：layout 注入时官方
800×549 底图（Static0..13 图集）+ Button0..9 按钮板铺底；支持动作接管官方按钮
几何（Button0=新战役/Button1=读档/Button5=选项/Button7=退出——ID 90/91/95/97
直源），未支持官方板（save/multiplayer/return/encyclopedia/skirmish）绘制但
无文字 no-op 留痕；TextID 27600+ 无字符串表资产 → 本地文案叠加（V5 同口径）。
无资产/解析失败 → 程序化面板逐字节不变。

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

    from pymc2.infrastructure.mc2_assets import ButtonLayout

MENU_TITLE = "MechCommander 2 — PyMC2"
MENU_ITEMS = (
    "新战役",
    "读档",
    "选项",
    "退出",
)  # 官方 New Campaign/Load Game/Options/Exit 语义（Multiplayer 超出单机复刻范围留痕）
_MENU_ACTIONS = ("campaign", "load", "options", "quit")  # 与 MENU_ITEMS 序对齐（activate 同源）
_BACK = -1  # 任务选择 ESC 返回主菜单哨兵

# V5b 官方按钮几何（mcl_mm.fit Button 段直源）：动作 → 官方按钮序号。
_MENU_BUTTON_BY_ACTION = {"campaign": 0, "load": 1, "options": 5, "quit": 7}
# 本地文案（TextID 27600-27617 无字符串表资产——官方英文语义本地化叠加留痕）。
_OFFICIAL_BUTTON_TEXT = {
    0: "新战役",
    1: "读档",
    2: "存档",
    3: "联机",
    4: "返回游戏",
    5: "选项",
    6: "百科",
    7: "退出",
    8: "遭遇战",
}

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
    """主菜单纯逻辑：↑↓ 移动、RETURN 激活、ESC 退出、鼠标点击/悬停。

    V5b：official_rects 注入（动作 → 官方按钮 Rect，mcl_mm.fit 直源几何）时
    鼠标命中走官方矩形；键盘路径不变（选中序号 = MENU_ITEMS 序）。"""

    selected: int = 0
    official_rects: dict[str, pygame.Rect] | None = None  # V5b 官方几何（None=程序化）

    def move(self, delta: int) -> None:
        self.selected = (self.selected + delta) % len(MENU_ITEMS)

    def activate(self) -> str:
        """RETURN → 菜单项语义（"campaign" | "load" | "options" | "quit"）。"""
        return ("campaign", "load", "options", "quit")[self.selected]

    def item_at(self, pos: tuple[int, int], origin: tuple[int, int], step: int) -> int | None:
        """鼠标命中菜单项序号（未命中 None）。官方矩形在场 → 按钮几何命中。"""
        if self.official_rects is not None:
            for index, action in enumerate(_MENU_ACTIONS):
                if self.official_rects.get(action, pygame.Rect(0, 0, 0, 0)).collidepoint(pos):
                    return index
            return None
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

    def handle(self, event: pygame.event.Event, origin: tuple[int, int], step: int, width: int = 480) -> int | None:
        """事件 → 选择结果：>=0 任务序号；_BACK 返回主菜单；None 未消费。
        width = 命中区宽（V5c 官方模式传 CMRect3 宽 255）。"""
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
            row = self._row_at(event.pos, origin, step, width)
            if row is not None:
                self.selected = row
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            row = self._row_at(event.pos, origin, step, width)
            if row is not None:
                self.selected = row
                return row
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


def official_menu_rects(layout: ButtonLayout, offset: tuple[int, int]) -> dict[str, pygame.Rect]:
    """V5b：官方布局 Button 段 pieces → 动作 → 屏幕矩形（offset 平移居中后）。

    mcl_mm.fit Button 段名 Button0..9 直源（_MENU_BUTTON_BY_ACTION 映射支持动作）。"""
    rects: dict[str, pygame.Rect] = {}
    ox, oy = offset
    for action, button_index in _MENU_BUTTON_BY_ACTION.items():
        piece = next((p for p in layout.pieces if p.name == f"Button{button_index}"), None)
        if piece is not None:
            rects[action] = pygame.Rect(
                piece.dest[0] + ox, piece.dest[1] + oy, piece.surface.get_width(), piece.surface.get_height()
            )
    return rects


def _draw_official_main_menu(
    surface: pygame.Surface, menu: MainMenuState, layout: ButtonLayout, offset: tuple[int, int]
) -> tuple[int, int]:
    """V5b 官方主菜单绘制：mcl_mm.fit pieces 铺底 + 支持按钮本地文案叠加
    （选中高亮）+ 底部键位提示。未支持官方板留白 no-op（留痕）。"""
    surface.fill((0, 0, 0))  # 官方拼贴不满窗（800×549）——清屏防旧帧文字残留
    ox, oy = offset
    for piece in layout.pieces:  # Static 铺底 + Button 板（pieces 序 = Static 先 Button 后）
        surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    font_item = _menu_font(22, bold=True)
    font_hint = _menu_font(18)
    width, height = surface.get_size()
    for index, action in enumerate(_MENU_ACTIONS):
        button_piece = next((p for p in layout.pieces if p.name == f"Button{_MENU_BUTTON_BY_ACTION[action]}"), None)
        if button_piece is None:
            continue
        color = _SELECTED_COLOR if index == menu.selected else _ITEM_COLOR
        label = _OFFICIAL_BUTTON_TEXT[_MENU_BUTTON_BY_ACTION[action]]
        text = font_item.render(label, True, color)
        dest = (button_piece.dest[0] + ox, button_piece.dest[1] + oy)
        center = (dest[0] + button_piece.surface.get_width() // 2, dest[1] + button_piece.surface.get_height() // 2)
        surface.blit(text, text.get_rect(center=center))
    hint = font_hint.render("↑/W ↓/S 选择  RETURN 确认  ESC 退出", True, _HINT_COLOR)
    surface.blit(hint, (width // 2 - hint.get_width() // 2, height - 30))
    return (0, 0)  # 官方模式命中走 official_rects（origin/step 不消费）


def draw_main_menu(
    surface: pygame.Surface,
    menu: MainMenuState,
    layout: ButtonLayout | None = None,
    offset: tuple[int, int] = (0, 0),
) -> tuple[int, int]:
    """主菜单绘制（V5b 双路径）：官方 mcl_mm.fit 布局在场 → 位图铺底 + 官方按钮
    几何接管（文案本地叠加）；None → 程序化面板逐字节不变（存量口径）。
    返回菜单项命中区 origin（官方模式 (0,0)——命中走 state.official_rects）。"""
    if layout is not None:
        return _draw_official_main_menu(surface, menu, layout, offset)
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


def draw_mission_select(
    surface: pygame.Surface,
    select: MissionSelectState,
    layout: ButtonLayout | None = None,
    offset: tuple[int, int] = (0, 0),
) -> tuple[int, int]:
    """任务选择绘制（V5c 双路径）：官方 MCL_CM_Layout.fit 布局在场 → CMStatic 战役
    地图铺底 + 任务列表叠进官方地图区（CMRect3 直源）；None → 程序化面板逐字节
    不变。返回命中区 origin（官方模式 = CMRect3 屏区左上；行宽 255 见
    OFFICIAL_MISSION_LIST_RECT，step 由调用方按 mission_list_step 计算）。"""
    if layout is not None:
        return _draw_official_mission_select(surface, select, layout, offset)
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


OFFICIAL_MISSION_LIST_RECT = pygame.Rect(439, 92, 255, 255)  # CMRect3 直源（官方地图列表区）


def mission_list_step(titles: int) -> int:
    """官方列表行距（CMRect3 高 255 内均布；22-36 px 钳）。"""
    return max(22, min(36, OFFICIAL_MISSION_LIST_RECT.h // max(1, titles)))


def _draw_official_mission_select(
    surface: pygame.Surface, select: MissionSelectState, layout: ButtonLayout, offset: tuple[int, int]
) -> tuple[int, int]:
    """V5c 官方任务选择绘制：CMStatic 战役地图铺底 + 任务列表叠进官方地图区 +
    底部键位提示（无按钮段——交互保持键盘/列表命中）。"""
    ox, oy = offset
    for piece in layout.pieces:
        surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    list_rect = OFFICIAL_MISSION_LIST_RECT.move(ox, oy)
    font_item = _menu_font(20)
    step = mission_list_step(len(select.titles))
    for index, mission_title in enumerate(select.titles):
        color = _SELECTED_COLOR if index == select.selected else _ITEM_COLOR
        text = font_item.render(("> " if index == select.selected else "  ") + mission_title, True, color)
        surface.blit(text, (list_rect.x + 8, list_rect.y + 4 + index * step))
    font_hint = _menu_font(18)
    hint = font_hint.render("↑/W ↓/S 选择  RETURN 开始  ESC 返回", True, _HINT_COLOR)
    surface.blit(hint, (list_rect.x, list_rect.bottom + 10))
    return (list_rect.x, list_rect.y)


def mission_titles(missions: Sequence[object]) -> tuple[str, ...]:
    """MissionDef 序列 → 选择列表标题（f"{index+1}. {title}"）。"""
    return tuple(f"{i + 1}. {getattr(m, 'title', str(m))}" for i, m in enumerate(missions))
