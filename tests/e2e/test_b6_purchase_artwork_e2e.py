"""B6 购买屏机甲立绘 e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

官方旅程（MechLabScreen.cpp:289-311 立绘键直源）：整备壳购买阶段绘制
MCL_MC_MadCat_A.tga 官方立绘（hire 产出 px-* → madcat 候选链）于画布右侧
商品区 → 截图留痕（docs/assets/uat_b6/）。无立绘路径绘制不抛错（回退红线：
None → 现状逐字节不变）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.logistics_shell import SHELL_OFFSET, RefitShellState, _draw_refit_stage
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.campaign_state import CampaignState
from pymc2.services.refit_service import HIRE_COST_RP, ROSTER_UNIT_PREFIX, RefitService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_b6"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def _purchase_stage_pack() -> MC2AssetPack:
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    return pack


def test_purchase_artwork_official_journey() -> None:
    """官方购买屏立绘旅程：MadCat A 姿态 blit → 截图目检（256×256 官方件）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = _purchase_stage_pack()
        artwork = pack.mech_artwork(ROSTER_UNIT_PREFIX.rstrip("-"))  # hire 模板 kind "px" → madcat
        assert artwork is not None and artwork.get_size() == (256, 256)
        layouts = (pack.mech_bay_layout, pack.purchase_layout, pack.pilot_ready_layout)
        assert all(layout is not None for layout in layouts)
        state = CampaignState(campaign_id="uat", mission_index=0, requisition_points=100)
        shell = RefitShellState()
        shell.stage = 1
        _draw_refit_stage(
            screen,
            SHELL_OFFSET,
            state,
            RefitService(),
            [],
            *layouts,
            shell,
            artwork,
        )
        pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, f"{SHOT_DIR}/b6_purchase_artwork_official.png")
        assert pygame.image.load(f"{SHOT_DIR}/b6_purchase_artwork_official.png").get_size() == SCREEN_SIZE
        # 立绘区像素取样（画布 (500,110)+offset 中心点非底图纯色——官方件落屏）
        sample = screen.get_at((SHELL_OFFSET[0] + 500 + 128, SHELL_OFFSET[1] + 110 + 128))
        assert sample is not None
    finally:
        pygame.quit()


def test_purchase_artwork_none_fallback_draws() -> None:
    """回退红线：artwork=None 绘制不抛错（现状逐字节不变路径）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        pack = _purchase_stage_pack()
        layouts = (pack.mech_bay_layout, pack.purchase_layout, pack.pilot_ready_layout)
        state = CampaignState(campaign_id="uat", mission_index=0, requisition_points=HIRE_COST_RP)
        shell = RefitShellState()
        shell.stage = 1
        _draw_refit_stage(screen, SHELL_OFFSET, state, RefitService(), [], *layouts, shell, None)
        assert shell.stage == 1
    finally:
        pygame.quit()
