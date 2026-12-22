"""C4 开场 splash e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

官方旅程（MainMenu.cpp:56 SplashIntro::init 直源）：黑幕 + SplashIntro
logo 件（mcl_splashscreenintro_1.tga @0,0 256×256）+ 标题卡/叙事行叠加 →
截图留痕（docs/assets/uat_c4/）。程序化回退路径并存截图对照（回退红线：
缺件 → 现状逐字节不变）。淡入淡出动画挂起留痕（静态初帧口径）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.load_screen import IntroScreenState, draw_intro_screen
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_c4"
CANVAS_OFFSET = (240, 60)  # 官方 800×600 画布 → 1280×720 窗口居中
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_splash_journey() -> None:
    """官方 splash 旅程：logo 件落屏 + 标题卡叠加 → 截图目检。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        logo = pack.splash_logo
        assert logo is not None and logo.dest == (0, 0) and logo.size == (256, 256)
        draw_intro_screen(screen, IntroScreenState(), logo, CANVAS_OFFSET)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, f"{SHOT_DIR}/c4_splash_official.png")
        assert pygame.image.load(f"{SHOT_DIR}/c4_splash_official.png").get_size() == SCREEN_SIZE
    finally:
        pygame.quit()


def test_procedural_fallback_screenshot() -> None:
    """回退红线截图对照：无官方件 → 程序化标题卡（现状口径）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        draw_intro_screen(screen, IntroScreenState())
        pygame.image.save(screen, f"{SHOT_DIR}/c4_splash_fallback.png")
        assert screen.get_at((2, 2))[:3] == (8, 10, 14)
    finally:
        pygame.quit()
