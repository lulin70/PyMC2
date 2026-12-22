"""A1 mc2.fx 官方贴图粒子 e2e（缺口弥补总方案 A1 波）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：create_game 注入
直源库 + 纹理源（pack._sprites.get）→ impact 贴图粒子迸发（tex=FX00/FX01
Data/TGL/128 直源、尺寸 2×halfHeight×pScale×0.6 官方口径）→ 渲染取景爆点帧
→ 截图留痕（docs/assets/uat_a1/）。无纹理源回退程序化由单测覆盖。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.particles import FX_BURST_COUNT_CAP, FX_SIZE_MAX_PX, FX_SIZE_MIN_PX
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_a1"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_fx_texture_impact_journey() -> None:
    """贴图粒子旅程：create_game 注入库+纹理源 → impact 贴图迸发 → 渲染取景
    爆点帧 → 截图留痕 → 无纹理源 director 同库色通道回退（隔离对照）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)

    # 注入口径：库 + 纹理源回调（pack._sprites——FX*.tga 已在小写 stem 索引）
    assert game.fx._fx_library is not None
    assert game.fx._texture_source is not None
    assert game.fx._texture_source("FX00") is not None
    assert game.fx._texture_source("FX01") is not None

    # combat_hook 同链：impact 事件（battle_service._resolve_impact payload 同构）
    game.fx.on_event(
        "impact",
        {"will_hit": True, "impact_x": 640.0, "impact_y": 360.0, "damage": 5, "location": None, "wtype": "ENERGY"},
    )
    assert game.fx.pool.count_kind("explosion") == FX_BURST_COUNT_CAP
    assert game.fx.pool.tex[0] in {"FX00", "FX01"}
    assert game.fx.pool.color[0] is None  # 贴图自带色
    assert game.fx.pool.additive[0] is True  # 火系 OneOne 加色直源
    assert FX_SIZE_MIN_PX <= game.fx.pool.size[0] <= FX_SIZE_MAX_PX

    # 渲染取景爆点：先推进数帧让迸发粒子径向散开（贴图卡片簇显形，非重叠白点）
    for _ in range(8):
        game.fx.update(game.service, 0.05)
    game.renderer.render(game.service, 0.0, 0.0)
    assert any(key[0].startswith("texadd#") for key in game.fx._surface_cache)  # 贴图烘焙实证（非圆点回退）
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/a1_fx_texture_impact.png")
    assert pygame.image.load(f"{SHOT_DIR}/a1_fx_texture_impact.png").get_size() == SCREEN_SIZE

    # 隔离对照：同库无纹理源 → 色通道回退（V4 口径，tex=None）
    fresh = main_module.FXDirector()
    fresh.set_fx_library(game.fx._fx_library)
    fresh.on_event(
        "impact",
        {"will_hit": True, "impact_x": 640.0, "impact_y": 360.0, "damage": 5, "location": None, "wtype": "ENERGY"},
    )
    assert fresh.pool.tex[0] is None
    assert fresh.pool.color[0] is not None
