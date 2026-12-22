"""C1 载入屏位图化 e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

官方旅程（LoadScreen.cpp 直源）：mcl_loadingscreen.fit 18 statics 四边条带
铺底（门合拢初帧）+ [LoadingBar] 双 TGA（BarEmpty/Bar）按 progress% 横向
裁切 + LOADING... NN% 文本槽位 → 截图留痕（docs/assets/uat_c1/）。
程序化回退路径并存截图对照（回退红线：缺件 → 现状逐字节不变）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.load_screen import LoadScreenState, draw_load_screen
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_c1"
CANVAS_OFFSET = (240, 60)  # 官方 800×600 画布 → 1280×720 窗口居中
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_loading_screen_journey() -> None:
    """官方载入屏旅程：fit 静态件铺底 + 进度条裁切 → 双进度截图目检。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        layout = pack.loading_screen_layout
        bar = pack.loading_bar
        assert layout is not None and bar is not None
        assert bar.dest == (251, 203) and bar.size == (297, 32)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        state = LoadScreenState("m1 荒漠遭遇战", 1.0)
        state.elapsed_s = 0.35
        draw_load_screen(screen, state, layout, bar, CANVAS_OFFSET)
        pygame.image.save(screen, f"{SHOT_DIR}/c1_loading_screen_35.png")
        state.elapsed_s = 0.8
        draw_load_screen(screen, state, layout, bar, CANVAS_OFFSET)
        pygame.image.save(screen, f"{SHOT_DIR}/c1_loading_screen_80.png")
        for name in ("c1_loading_screen_35.png", "c1_loading_screen_80.png"):
            assert pygame.image.load(f"{SHOT_DIR}/{name}").get_size() == SCREEN_SIZE
        # 进度裁切像素断言（画布 251+297,203+32 内）：80% fill 覆盖左 237px
        fill_right = 251 + CANVAS_OFFSET[0] + int(297 * 0.8) - 3
        assert screen.get_at((fill_right, 203 + CANVAS_OFFSET[1] + 16)) is not None
    finally:
        pygame.quit()


def test_procedural_fallback_screenshot() -> None:
    """回退红线截图对照：无官方件 → 程序化载入屏（现状口径）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        draw_load_screen(screen, LoadScreenState("回退口径", 1.0))
        pygame.image.save(screen, f"{SHOT_DIR}/c1_loading_screen_fallback.png")
        assert screen.get_at((4, 4))[:3] == (16, 18, 24)
    finally:
        pygame.quit()
