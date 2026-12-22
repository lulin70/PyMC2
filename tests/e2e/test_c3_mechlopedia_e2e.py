"""C3 百科位图化 e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

官方旅程（Mechlopedia.cpp 直源）：mcl_en.fit Static0..34 机框铺底 +
名册叠进官方 Rect0 列表区 (25,268) 240×243 + 体卡叠加官方内容区 →
截图留痕（docs/assets/uat_c3/）。程序化回退路径并存截图对照（回退
红线：缺件 → 现状逐字节不变）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.domain.entities.mech import Faction, Mech
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.mechlopedia import MechlopediaState, draw_mechlopedia
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_c3"
CANVAS_OFFSET = (240, 60)  # 官方 800×600 画布 → 1280×720 窗口居中
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def _state() -> MechlopediaState:
    return MechlopediaState([Mech("px-01", Faction.PLAYER, 0.0, 0.0), Mech("ex-01", Faction.PLAYER, 3.0, 2.0)])


def test_official_mechlopedia_journey() -> None:
    """官方百科旅程：mcl_en.fit 铺底 + Rect0 列表叠加 + 体卡 → 截图目检。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        layout = pack.mechlopedia_layout
        list_rect = pack.mechlopedia_list_rect
        assert layout is not None and list_rect is not None
        assert list_rect == pygame.Rect(25, 268, 240, 243)  # 官方列表区直源
        draw_mechlopedia(screen, _state(), layout, list_rect, CANVAS_OFFSET)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, f"{SHOT_DIR}/c3_mechlopedia_official.png")
        assert pygame.image.load(f"{SHOT_DIR}/c3_mechlopedia_official.png").get_size() == SCREEN_SIZE
    finally:
        pygame.quit()


def test_procedural_fallback_screenshot() -> None:
    """回退红线截图对照：无官方件 → 程序化百科（现状口径）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        draw_mechlopedia(screen, _state())
        pygame.image.save(screen, f"{SHOT_DIR}/c3_mechlopedia_fallback.png")
        assert screen.get_at((2, 2))[:3] == (8, 12, 18)
    finally:
        pygame.quit()
