"""C2 选项屏位图化 e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

官方旅程（OptionsScreenWrapper.cpp:36 直源）：mcl_options.fit Statics 铺底
+ Button0..5（四页签 + cancel/accept）+ 音量控件叠加（audio 页
MusicVolume/BettyVolume 官方键语义）→ 截图留痕（docs/assets/uat_c2/）。
程序化回退路径并存截图对照（回退红线：缺件 → 现状逐字节不变）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.options_menu import OptionsMenuState, draw_options_menu
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_c2"
CANVAS_OFFSET = (240, 60)  # 官方 800×600 画布 → 1280×720 窗口居中
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_options_screen_journey() -> None:
    """官方选项屏旅程：fit 铺底 + 音量控件叠加 → 截图目检。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        layout = pack.options_layout
        assert layout is not None
        assert any(piece.dest == (144, 525) for piece in layout.pieces)  # Button4 cancel 官方位
        draw_options_menu(screen, OptionsMenuState(0.7, 0.4), layout, CANVAS_OFFSET)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, f"{SHOT_DIR}/c2_options_screen_official.png")
        assert pygame.image.load(f"{SHOT_DIR}/c2_options_screen_official.png").get_size() == SCREEN_SIZE
    finally:
        pygame.quit()


def test_procedural_fallback_screenshot() -> None:
    """回退红线截图对照：无官方件 → 程序化选项屏（现状口径）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        draw_options_menu(screen, OptionsMenuState(0.7, 0.4))
        pygame.image.save(screen, f"{SHOT_DIR}/c2_options_screen_fallback.png")
        assert screen.get_at((2, 2))[:3] == (8, 12, 18)
    finally:
        pygame.quit()
