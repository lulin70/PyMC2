"""C5 官方字体直源 e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

官方旅程（Font3D.hpp 直源 + fit Font=27781「agency fb 17」注释语义）：
pack.official_font(17) 解析 AgencyFB17.d3f → LOADING 文案官方字形渲染于
载入屏官方文本槽位 → 截图留痕（docs/assets/uat_c5/）。程序化回退路径
并存截图对照（回退红线：缺件 → 现状逐字节不变）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.d3f_font import D3FFont, render_text
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.load_screen import LoadScreenState, draw_load_screen
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_c5"
CANVAS_OFFSET = (240, 60)  # 官方 800×600 画布 → 1280×720 窗口居中
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_font_glyphs_journey() -> None:
    """官方字形旅程：AgencyFB17 解析 → LOADING 官方字形落槽位 → 截图目检。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        font = pack.official_font(17)
        assert isinstance(font, D3FFont)
        assert font.face.lower().startswith("agency")
        glyph_surface = render_text(font, "LOADING... 50%")
        assert glyph_surface is not None and glyph_surface.get_width() > 0
        layout = pack.loading_screen_layout
        bar = pack.loading_bar
        assert layout is not None and bar is not None
        state = LoadScreenState("m1 荒漠遭遇战", 1.0)
        state.elapsed_s = 0.5
        draw_load_screen(screen, state, layout, bar, CANVAS_OFFSET, font)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, f"{SHOT_DIR}/c5_official_font_loading.png")
        assert pygame.image.load(f"{SHOT_DIR}/c5_official_font_loading.png").get_size() == SCREEN_SIZE
    finally:
        pygame.quit()


def test_system_font_fallback_screenshot() -> None:
    """回退红线截图对照：official_font=None → LOADING 系统字体（C1 口径）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        layout = pack.loading_screen_layout
        bar = pack.loading_bar
        assert layout is not None and bar is not None
        state = LoadScreenState("回退口径", 1.0)
        draw_load_screen(screen, state, layout, bar, CANVAS_OFFSET, None)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, f"{SHOT_DIR}/c5_font_fallback.png")
        assert screen.get_at((4, 4))[:3] == (0, 0, 0)
    finally:
        pygame.quit()
