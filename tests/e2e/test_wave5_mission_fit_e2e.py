"""波5 官方任务 .fit e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

旅程：官方战役树接管 → 组 5 首关（mc2_06）官方 .fit 敌方编制直读入场
（CSVFile 官方名显形 + pv* 载具分派 + Damage 扣减）→ 打印取证 + 开局截图
（docs/assets/uat_wave5/）。mc2_01 实证口径：3 玩家 + 26 敌方。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_fit import parse_mission_fit
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_wave5"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


class TestRealMissionFit:
    """真资产定向：官方任务文件直读取证。"""

    def test_mc2_01_roster(self) -> None:
        """mc2_01.fit 直读：3 玩家 + 26 敌方 + pv 载具混合 + 光照 pitch 50。"""
        fit = parse_mission_fit(_REAL_ROOT / "Data" / "Missions" / "mc2_01.fit")
        assert fit is not None
        assert fit.name == "mc2_01"
        assert len(fit.allies) == 3 and len(fit.enemies) == 26
        assert any(p.is_vehicle for p in fit.enemies)  # pv20500 载具族在编
        assert fit.lighting is not None and fit.lighting.light_pitch == 50.0

    def test_pack_mission_fit_cache(self) -> None:
        """pack.mission_fit 注入链：identity 缓存 + 官方名直读。"""
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        fit = pack.mission_fit("mc2_01")
        assert fit is not None
        assert pack.mission_fit("mc2_01") is fit
        assert pack.mission_fit("nonexistent_mission") is None


def test_official_mission_journey() -> None:
    """官方任务旅程：树模式组 5 首关官方编制入场 → 开局截图目检。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    tree = pack.campaign_tree
    assert tree is not None
    # 官方编制入场（链路同口径：current_def → start_mission；树 + 官方 .fit 注入）
    from pymc2.services.campaign_state import CampaignState
    from pymc2.services.mission_chain import MissionChain

    chain = MissionChain(tree=tree, assets=pack)
    group = tree.groups[4]  # 组 5（0 起）
    mission = group.missions[0]
    fit = pack.mission_fit(mission.file_name)
    assert fit is not None and len(fit.enemies) > 0
    state = CampaignState(campaign_id="wave5-e2e")
    state.group_index = 4
    state.mission_index = 0
    battle = chain.start_mission(state)
    enemy_ids = sorted(m.id for m in battle.mechs.values() if m.faction.value == "enemy")
    assert len(enemy_ids) == len(fit.enemies)  # 官方编制全量入场
    assert any(not uid.startswith("ex-") for uid in enemy_ids)  # 官方 CSVFile 名显形（非程序化 ex-*）
    print(f"[wave5] {mission.file_name} 官方编制：{len(enemy_ids)} 敌方 → {enemy_ids[:6]}...")
    # 渲染开局帧 → 截图（复用 create_game 渲染器；battle 为官方编制战局）
    game = main_module.create_game(screen, projection="top", asset_pack=pack)
    game.renderer.render(battle, 0.0, 0.0)
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/wave5_official_mission_start.png")
    assert pygame.image.load(f"{SHOT_DIR}/wave5_official_mission_start.png").get_size() == SCREEN_SIZE
