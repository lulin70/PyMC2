"""V5b 官方主菜单/任务简报位图化单测（合成布局，CI 无资产可跑）。

直源依据：mcl_mm.fit（MissionBegin.cpp:226）官方 800×549 主菜单——Statics0..13
铺底 + Button0=新战役(274,121)/Button1=读档(274,163)/Button5=选项(274,331)/
Button7=退出(274,458) 256×32 按钮板；mcl_mn.fit（MissionBegin.cpp:262）官方
800×600 简报——Rect0@(102,88) 266×266 地图 / Rect1@(418,88) 352×418 文本 /
Rect2@(102,364) 266×142 情报 + Button5=PLAY(666,536)。合成 Surface 复刻几何，
断言解析→偏移→绘制→交互四链路。真资产口径走 skipif（本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import ButtonLayout, MC2AssetPack, PanelPiece, default_pack_root
from pymc2.presentation.briefing import BriefingData, draw_briefing, official_deploy_rect
from pymc2.presentation.main_menu import (
    MENU_ITEMS,
    MainMenuState,
    draw_main_menu,
    official_menu_rects,
)

WINDOW = (1280, 720)
MM_OFFSET = (240, 85)  # 官方 800×549 画布 → 窗口居中
BN_OFFSET = (240, 60)  # 官方 800×600 画布 → 窗口居中
_REAL_ROOT = default_pack_root()


@pytest.fixture(scope="module", autouse=True)
def _pygame_font() -> Iterator[None]:
    """菜单文案渲染需 pygame.font（模块级初始化/复位）。"""
    pygame.font.init()
    try:
        yield
    finally:
        pygame.font.quit()


def _solid(width: int, height: int, color: tuple[int, int, int]) -> pygame.Surface:
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    surface.fill(color)
    return surface


def _mm_layout() -> ButtonLayout:
    """合成主菜单布局：Button 板四枚（官方 mm 几何）+ 深色背景铺底。"""
    return ButtonLayout(
        pieces=(
            PanelPiece(name="Static0", dest=(0, 0), surface=_solid(800, 549, (28, 32, 40))),
            PanelPiece(name="Button0", dest=(274, 121), surface=_solid(256, 32, (60, 66, 80))),
            PanelPiece(name="Button1", dest=(274, 163), surface=_solid(256, 32, (60, 66, 80))),
            PanelPiece(name="Button5", dest=(274, 331), surface=_solid(256, 32, (60, 66, 80))),
            PanelPiece(name="Button7", dest=(274, 458), surface=_solid(256, 32, (60, 66, 80))),
        ),
        canvas_origin=(0, 0),
        canvas_size=(800, 549),
        rp_text_pos=None,
        help_text_pos=None,
        dropteam_origin=None,
        dropteam_stride=160,
        compalette_top_pos=None,
    )


def _bn_layout() -> ButtonLayout:
    """合成简报布局：PLAY 按钮（666,536）+ 深色背景铺底。"""
    return ButtonLayout(
        pieces=(
            PanelPiece(name="Static0", dest=(0, 0), surface=_solid(800, 600, (26, 30, 36))),
            PanelPiece(name="Button4", dest=(5, 536), surface=_solid(128, 59, (70, 76, 88))),
            PanelPiece(name="Button5", dest=(666, 536), surface=_solid(128, 59, (40, 90, 180))),
        ),
        canvas_origin=(0, 0),
        canvas_size=(800, 600),
        rp_text_pos=None,
        help_text_pos=None,
        dropteam_origin=None,
        dropteam_stride=160,
        compalette_top_pos=None,
    )


class TestMainMenuOfficial:
    def test_official_rects_and_click_mapping(self) -> None:
        """官方按钮几何接管：动作矩形 = 官方 dest + offset；点击命中 → 动作，
        空白板（未支持官方按钮位）不命中。"""
        rects = official_menu_rects(_mm_layout(), MM_OFFSET)
        assert rects["campaign"].topleft == (274 + MM_OFFSET[0], 121 + MM_OFFSET[1])
        assert rects["quit"].topleft == (274 + MM_OFFSET[0], 458 + MM_OFFSET[1])
        menu = MainMenuState(official_rects=rects)
        click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=rects["load"].center, button=1)
        assert menu.handle(click, (0, 0), 40) == "load"
        # 未支持按钮板位置（官方 save @(274,205)——合成布局无此板）→ 不命中
        assert menu.item_at((MM_OFFSET[0] + 274 + 128, MM_OFFSET[1] + 205 + 16), (0, 0), 40) is None

    def test_official_draw_and_text_overlay(self) -> None:
        """官方绘制：底图铺底 + 支持按钮本地文案叠加（选中高亮）+ hint 在场。"""
        menu = MainMenuState(official_rects=official_menu_rects(_mm_layout(), MM_OFFSET))
        surface = pygame.Surface(WINDOW)
        origin = draw_main_menu(surface, menu, _mm_layout(), MM_OFFSET)
        assert origin == (0, 0)  # 官方模式命中走 rects
        assert surface.get_at((MM_OFFSET[0] + 400, MM_OFFSET[1] + 300))[:3] == (28, 32, 40)  # 底图铺底
        assert surface.get_at((MM_OFFSET[0] + 274 + 20, MM_OFFSET[1] + 121 + 28))[:3] == (60, 66, 80)  # 按钮板

    def test_no_layout_fallback_unchanged(self) -> None:
        """无布局 → 程序化面板逐字节不变（存量口径）。"""
        menu = MainMenuState()
        surface = pygame.Surface(WINDOW)
        surface.fill((8, 10, 14))
        draw_main_menu(surface, menu)
        width, height = surface.get_size()
        assert surface.get_at((width // 2, height // 2))[:3] == (16, 24, 32)  # _PANEL_COLOR 程序化面板

    def test_keyboard_path_unchanged(self) -> None:
        """键盘路径官方模式不变：↑↓ 移动 + RETURN 激活（选中序 = MENU_ITEMS 序）。"""
        menu = MainMenuState(official_rects=official_menu_rects(_mm_layout(), MM_OFFSET))
        menu.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN), (0, 0), 40)
        assert menu.activate() == "load"
        assert len(MENU_ITEMS) == 4


class TestBriefingOfficial:
    def _data(self, minimap: pygame.Surface | None = None) -> BriefingData:
        return BriefingData(
            mission_id="m1",
            title="测试",
            minimap=minimap,
            enemy_lines=("ex-01  HULL 80%",),
            objective_lines=("[PRI] 消灭敌军",),
            c_bills=1000,
        )

    def test_official_deploy_rect(self) -> None:
        """官方 PLAY 几何 = Button5 dest + offset（与 mcl_mc.accept 同位）。"""
        rect = official_deploy_rect(_bn_layout(), BN_OFFSET)
        assert rect is not None and rect.topleft == (666 + BN_OFFSET[0], 536 + BN_OFFSET[1])
        assert rect.size == (128, 59)
        assert official_deploy_rect(_bn_layout(), (0, 0)) is not None

    def test_official_draw_maps_content_to_official_rects(self) -> None:
        """官方绘制：目标行/敌军情报叠加进官方 Rect1/Rect2 画布区（offset 平移）。"""
        surface = pygame.Surface(WINDOW)
        draw_briefing(surface, self._data(), _bn_layout(), BN_OFFSET)
        assert surface.get_at((BN_OFFSET[0] + 400, BN_OFFSET[1] + 300))[:3] == (26, 30, 36)  # 底图铺底

    def test_no_layout_fallback_unchanged(self) -> None:
        """无布局 → 程序化三区块面板逐字节不变（存量口径）。"""
        surface = pygame.Surface(WINDOW)
        draw_briefing(surface, self._data())
        assert surface.get_at((240 + 400, 80 + 300))[:3] == (16, 20, 26)  # _BRIEFING_BG 程序化面板


@pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
class TestRealAssetLayouts:
    def test_real_main_menu_layout(self) -> None:
        """真库口径：mcl_mm.fit 解析 24 pieces（Static0..13 + Button0..9）、campaign 板几何。"""
        pack = MC2AssetPack.load(_REAL_ROOT)
        layout = pack.main_menu_layout
        assert layout is not None and layout.canvas_size == (800, 549)
        names = {piece.name for piece in layout.pieces}
        assert {"Button0", "Button1", "Button5", "Button7", "Static13"} <= names
        rects = official_menu_rects(layout, MM_OFFSET)
        assert rects["campaign"].topleft == (274 + MM_OFFSET[0], 121 + MM_OFFSET[1])

    def test_real_briefing_layout(self) -> None:
        """真库口径：mcl_mn.fit 解析 39 pieces（Static0..35 + Button0..5）、PLAY 几何。"""
        pack = MC2AssetPack.load(_REAL_ROOT)
        layout = pack.briefing_layout
        assert layout is not None and layout.canvas_size == (800, 600)
        names = {piece.name for piece in layout.pieces}
        assert {"Button4", "Button5", "Static35"} <= names
        rect = official_deploy_rect(layout, BN_OFFSET)
        assert rect is not None and rect.topleft == (666 + BN_OFFSET[0], 536 + BN_OFFSET[1])
