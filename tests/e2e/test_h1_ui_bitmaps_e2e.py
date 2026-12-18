"""H1 官方 UI 位图 e2e（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H1）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：底栏官方按钮位图
（Button 段并入 pieces）+ blip.tga 官方显形 + TabRects 数据在场。截图留痕
（docs/assets/uat_h1/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_h1"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    pack = MC2AssetPack.load(_REAL_ROOT)  # 官方位图注入（主入口同链——create_game 缺省 None）
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top", asset_pack=pack)
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    return built


def test_official_panel_and_blip(game: main_module.Game) -> None:
    """底栏官方位图旅程：Button 段官方命令按钮并入预合成画布（非孤儿接线：
    renderer._build_panel_surface 直消 pieces）+ 官方 blip.tga 传感器显形 +
    TabRects 三页签数据在场（H5 页签波消费）。"""
    pack = MC2AssetPack.load(_REAL_ROOT)
    layout = pack.button_layout
    assert layout is not None
    assert sum(1 for piece in layout.pieces if piece.name.startswith("Button")) >= 20  # 官方命令按钮区
    assert len(layout.tab_rects) == 3  # TACMAP/SUPPORT/INFO（官方 TabRect0..2 直源）
    assert pack.blip_sprite is not None and pack.blip_sprite.get_size() == (16, 16)
    enemy = next(m for m in game.service.mechs.values() if m.faction.value == "enemy")
    game.service.sensor_strike((enemy.x, enemy.y))  # 敌区脉冲（官方 blip 显形）
    main_module.run_frame(game, 1 / 60)
    pygame.image.save(game.screen, f"{SHOT_DIR}/h1_official_panel_blip.png")
    main_module.run_frame(game, 1 / 60)
    pygame.image.save(game.screen, f"{SHOT_DIR}/h1_official_panel_blip2.png")
    for name in ("h1_official_panel_blip", "h1_official_panel_blip2"):
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
