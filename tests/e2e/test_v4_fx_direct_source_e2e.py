"""V4 mc2.fx 直源特效 e2e（docs/VISUAL_INTERACTION_GAP V4 收口波）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：create_game 注入
mc2.fx 直源库 → combat_hook impact 事件直源迸发（ENERGY→Generic_Hit）→ 渲染
一帧取景爆点 → 截图留痕（docs/assets/uat_v4/）。无库回退回归由单测覆盖。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.particles import FX_BURST_COUNT_CAP, FX_LIFE_CAP_S
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_v4"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_fx_direct_source_impact_journey() -> None:
    """直源特效旅程：create_game 注入 fx_library → impact(ENERGY) 直源迸发 →
    渲染取景爆点帧 → 截图留痕 → 无库 director 回退程序化（同链隔离）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)

    # 注入口径：官方库在场 + Generic_Hit 直源映射可达
    assert game.fx._fx_library is not None
    assert game.fx._fx_library.get("Generic_Hit") is not None
    assert game.fx._fx_library.get("Ground_Hit_Small") is not None

    # combat_hook 同链：impact 事件（battle_service._resolve_impact payload 同构）
    game.fx.on_event(
        "impact",
        {"will_hit": True, "impact_x": 640.0, "impact_y": 360.0, "damage": 5, "location": None, "wtype": "ENERGY"},
    )
    assert game.fx.pool.count_kind("explosion") == FX_BURST_COUNT_CAP  # Generic_Hit 合计 87 → 钳 48
    assert game.fx.pool.tex[0] in {"FX00", "FX01"}  # A1：贴图直源路径（create_game 注入纹理源）
    assert game.fx.pool.color[0] is None  # 贴图自带色
    assert game.fx.pool.max_life[0] <= FX_LIFE_CAP_S

    # 渲染一帧取景爆点（粒子层在渲染尾段 blit——非空池必出像素）+ 截图留痕
    game.renderer.render(game.service, 0.0, 0.0)
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/v4_fx_direct_source.png")
    assert pygame.image.load(f"{SHOT_DIR}/v4_fx_direct_source.png").get_size() == SCREEN_SIZE

    # miss 路径同链（Ground_Hit_Small 直源尘土 + 弹着标记）
    fresh = main_module.FXDirector()
    fresh.set_fx_library(game.fx._fx_library)
    fresh.on_event(
        "impact",
        {"will_hit": False, "impact_x": 640.0, "impact_y": 360.0, "damage": 0, "location": None, "wtype": "MISSILE"},
    )
    assert fresh.pool.count_kind("dust") == 8
    assert fresh.pool.count_kind("fade_marker") == 1
