"""T-C2 接线 E2E（docs/TC2_WIRING_PLAN_20261207 §4）：官方帧真实会话渲染 +
预热组合根首帧零卡顿。真实包 = 官方 Data/Art 面板 + TGL 机甲帧——与生产
_load_asset_pack 同源（最忠实组合根）；无真实资产环境 skipif（CI 跳过）。
截图 docs/assets/uat_tc2/（top/iso × 移动/静止）逐张目检（FR-2）。
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, Mech, Weapon
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_tc2"
FRAME_DT = 1 / 60
SCREEN_CENTER = (WINDOW_WIDTH_PX // 2, WINDOW_HEIGHT_PX // 2)
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "TGL").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）",
)


@pytest.fixture()
def real_pack() -> MC2AssetPack:
    assert _REAL_ROOT is not None
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    return pack


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def save_screenshot(surface: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(surface, str(path))
    assert path.stat().st_size > 0
    return path


def _center_mouse() -> None:
    pygame.mouse.set_pos(SCREEN_CENTER)


def _tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2)


def _move_battle(*, east: bool = False) -> BattleService:
    """px-01（R12-A 官方映射 werewolf）+ 敌 ex-01（urbanmech）构局：玩家下达东向移动指令。

    east=True：tile 东移入 iso 视界（cam(0,0) 东半带先例，W9 E4 同款）。"""
    home, foe, goal = ((16, 9), (23, 9), (22, 9)) if east else ((6, 8), (20, 8), (18, 8))
    battle = BattleService()
    battle.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center(home), weapon=Weapon("ppc", 25, 420.0, 2.0)))
    battle.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center(foe), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    px01 = battle.get("px-01")
    assert px01 is not None
    px01.move_to(*_tile_center(goal))
    return battle


def _static_battle(*, east: bool = False) -> BattleService:
    """双族静止构局（无交战目标锁定）：官方朝向帧 + 程序化卡双路径同屏。"""
    home, foe = ((16, 9), (23, 9)) if east else ((6, 8), (20, 8))
    battle = BattleService()
    battle.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center(home), weapon=Weapon("ppc", 25, 420.0, 2.0)))
    battle.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center(foe), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    return battle


class TestOfficialFramesRealSession:
    """FR-2：官方帧在真实会话（真实包 + 面板 HUD）top/iso 双投影渲染与截图留痕。"""

    def test_e1_top_move_official_walk_frame(
        self, screen: pygame.Surface, real_pack: MC2AssetPack, tmp_path: Path
    ) -> None:
        battle = _move_battle()
        game = main_module.create_game(screen, service=battle, asset_pack=real_pack, projection="top")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)
        assert "werewolfwalk" in real_pack._walk_stems_baked  # 预热 bake 落位（R12-A 映射 + 组合根接线生效）
        px01 = battle.get("px-01")
        assert px01 is not None
        walk = real_pack.scaled_mech_walk_sprite(px01.id, px01.heading, 0, 64)
        assert walk is not None and walk.get_size() == (64, 64)
        assert save_screenshot(game.screen, "tc2_top_move.png").exists()

    def test_e2_top_static_official_heading_frame(
        self, screen: pygame.Surface, real_pack: MC2AssetPack, tmp_path: Path
    ) -> None:
        battle = _static_battle()
        game = main_module.create_game(screen, service=battle, asset_pack=real_pack, projection="top")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)
        heading = real_pack.scaled_mech_heading_sprite("px-01", 0, 64)
        assert heading is not None and heading.get_size() == (64, 64)
        assert save_screenshot(game.screen, "tc2_top_static.png").exists()

    def test_e3_iso_move_official_walk_frame(
        self, screen: pygame.Surface, real_pack: MC2AssetPack, tmp_path: Path
    ) -> None:
        battle = _move_battle(east=True)
        game = main_module.create_game(screen, service=battle, asset_pack=real_pack, projection="isometric")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)
        assert save_screenshot(game.screen, "tc2_iso_move.png").exists()

    def test_e4_iso_static_official_heading_frame(
        self, screen: pygame.Surface, real_pack: MC2AssetPack, tmp_path: Path
    ) -> None:
        battle = _static_battle(east=True)
        game = main_module.create_game(screen, service=battle, asset_pack=real_pack, projection="isometric")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)
        assert save_screenshot(game.screen, "tc2_iso_static.png").exists()


class TestPreheatFirstFrameBudget:
    """FR-1：40 单位战局组合根预热后首帧 ≤33ms（lazy bake 已前置消卡顿）。"""

    def test_first_frame_within_budget(self, screen: pygame.Surface, real_pack: MC2AssetPack, tmp_path: Path) -> None:
        battle = BattleService()
        for i in range(1, 41):  # px-01..px-40：px-01→werewolf / px-02·03→bushwacker / 其余 px→madcat（R12-A 映射）
            tile = ((i - 1) % 20 + 2, (i - 1) // 20 + 5)
            battle.add_mech(
                Mech(
                    f"px-{i:02d}",
                    Faction.PLAYER,
                    *_tile_center(tile),  # type: ignore[arg-type]
                    weapon=Weapon("ppc", 25, 420.0, 2.0),
                )
            )
        game = main_module.create_game(screen, service=battle, asset_pack=real_pack)
        _center_mouse()
        t0 = time.perf_counter()
        main_module.run_frame(game, FRAME_DT)
        first_ms = (time.perf_counter() - t0) * 1000
        assert first_ms <= 33.0, f"预热后首帧 {first_ms:.1f}ms 超预算"
        assert "werewolfwalk" in real_pack._walk_stems_baked and "bushwackerwalk" in real_pack._walk_stems_baked
