"""T-C3 官方烧灼 overlay E2E（MC2_ASSET_COLLECTION_PLAN §3 T-C3）：真实包 crater →
官方 Scorch 纹理叠加渲染（top/iso 双投影截图目检）。无真实资产环境 skipif。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import MAP_TILES
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_tc3"
FRAME_DT = 1 / 60
SCREEN_CENTER = (WINDOW_WIDTH_PX // 2, WINDOW_HEIGHT_PX // 2)
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "Textures" / "64Overlays").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）",
)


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


class TestOfficialCraterOverlay:
    """官方 Scorch 纹理：crater 留痕 tile 上叠加渲染（渐变压暗之上互补层）。"""

    def test_e1_top_crater_scorch_overlay(self, screen: pygame.Surface, tmp_path: Path) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        grid_rows = [[2] * MAP_TILES for _ in range(MAP_TILES)]
        battle = BattleService(elevation=main_module.MutableElevationGrid(grid_rows))
        assert battle.elevation.crater((20, 12)) == 9  # 半径 1 → 3×3 留痕（U13 同款）
        assert battle.elevation.crater((24, 16), radius=0) == 1
        game = main_module.create_game(screen, service=battle, asset_pack=pack, projection="top")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)  # tick 尾 flush 重算回调 + 重烘焙
        assert len(battle.elevation.crater_tiles) == 10  # 3×3 + 单 tile
        assert save_screenshot(game.screen, "tc3_top_crater_scorch.png").exists()

    def test_e2_iso_crater_scorch_overlay(self, screen: pygame.Surface, tmp_path: Path) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        grid_rows = [[2] * MAP_TILES for _ in range(MAP_TILES)]
        battle = BattleService(elevation=main_module.MutableElevationGrid(grid_rows))
        assert battle.elevation.crater((20, 12)) == 9
        game = main_module.create_game(screen, service=battle, asset_pack=pack, projection="isometric")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)
        assert save_screenshot(game.screen, "tc3_iso_crater_scorch.png").exists()
