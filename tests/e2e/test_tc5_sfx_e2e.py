"""T-C5 官方音效 E2E（MC2_ASSET_COLLECTION_PLAN §3 T-C5）：真实包 + 真实战局开火
链路（combat_hook → AudioBus 官方 wav 装载与播放）。SDL dummy 音频静默不炸（DOD）。
无真实资产环境 skipif。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.audio import SFX_EVENT_FILES, SFX_KINDS
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
FRAME_DT = 1 / 60
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "Sound").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）",
)


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


class StaticRng:
    """恒命中随机源（T-C1 E2E 同款）：交战确定性。"""

    def random(self) -> float:
        return 0.0

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def _duel(rng: object) -> BattleService:
    """近距双机对峙（射程/LOS 内直接 fire_at；create_m2 口径武器）。"""
    battle = BattleService(rng=rng)  # type: ignore[arg-type]
    battle.add_mech(Mech("px-01", Faction.PLAYER, 6 * 32 + 16.0, 6 * 32 + 16.0, weapon=Weapon("ppc", 25, 420.0, 2.0)))
    battle.add_mech(Mech("ex-01", Faction.ENEMY, 8 * 32 + 16.0, 6 * 32 + 16.0, weapon=Weapon("mlaser", 15, 380.0, 1.5)))
    battle.selected_ids = ["px-01"]
    return battle


class TestOfficialSfxE2E:
    """真实用户开火路径：combat_hook 同帧双分发 → 官方 wav 装载 + dummy 静默播放。"""

    def test_e1_fire_chain_loads_official_sounds(self, screen: pygame.Surface, tmp_path: Path) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        battle = _duel(StaticRng())
        game = main_module.create_game(screen, service=battle, asset_pack=pack)
        assert battle.fire_at("px-01", "ex-01") is True  # 真实开火 → fire 事件（weapon_name=ppc）
        main_module.run_frame(game, FRAME_DT)  # 事件帧 flush（combat_hook 双分发）
        # 官方优先装载（fire:ppc 命中）+ 合成回退链恒等保持（DOD）
        assert "fire:ppc" in game.audio._sounds  # noqa: SLF001 - 组合根装配结果观察
        for kind in SFX_KINDS:
            assert kind in game.audio._sounds
        for key in SFX_EVENT_FILES:
            assert key in game.audio._sounds
        assert game.audio.enabled is True  # SDL dummy 音频可就绪（静默播放不炸）
        assert len(battle.projectiles) >= 1  # 弹丸链路有效（事件非空触发；敌方同帧可能还击）

    def test_e2_headless_no_pack_silent(self, screen: pygame.Surface) -> None:
        """无 pack 组合根：合成路径就绪 + 全事件链路不炸（恒等口径互证）。"""
        game = main_module.create_game(screen, service=_duel(StaticRng()))
        assert game.service.fire_at("px-01", "ex-01") is True
        main_module.run_frame(game, FRAME_DT)
        assert game.audio.enabled is True
        assert set(game.audio._sounds) == {
            *SFX_KINDS,
            "thunder",
            "thunder1",
            "thunder2",
            "thunder3",
            "thunder4",
        }  # noqa: SLF001 - 纯合成口径（A5 雷声池扩容）
