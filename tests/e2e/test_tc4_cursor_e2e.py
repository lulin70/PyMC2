"""T-C4 官方移动光标 E2E（MC2_ASSET_COLLECTION_PLAN §3 T-C4）：真实包选中机甲 +
移动指令 → cursors.fit Cursor0 官方帧渲染（top/iso 双投影截图目检）。无真实资产
环境 skipif。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_tc4"
FRAME_DT = 1 / 60
SCREEN_CENTER = (WINDOW_WIDTH_PX // 2, WINDOW_HEIGHT_PX // 2)
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "Art" / "cursors.fit").is_file(),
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


def _marker_battle() -> BattleService:
    """选中机甲 + 移动目标构局（marker 绘制前提：selected + move_target，renderer
    1512 口径）；目标 tile (20,12) 居中入镜。"""
    battle = BattleService()
    mech = Mech("px-01", Faction.PLAYER, 6 * 32 + 16.0, 6 * 32 + 16.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
    battle.add_mech(mech)
    mech.move_to(20 * 32 + 16.0, 12 * 32 + 16.0)
    battle.selected_ids = ["px-01"]
    return battle


class TestOfficialMoveCursor:
    """官方 Cursor0 光标帧：移动目的地渲染（T-B 程序化角框的官方替代）。"""

    def test_e1_top_move_cursor(self, screen: pygame.Surface, tmp_path: Path) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        game = main_module.create_game(screen, service=_marker_battle(), asset_pack=pack, projection="top")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)
        assert save_screenshot(game.screen, "tc4_top_move_cursor.png").exists()

    def test_e2_iso_move_cursor(self, screen: pygame.Surface, tmp_path: Path) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        game = main_module.create_game(screen, service=_marker_battle(), asset_pack=pack, projection="isometric")
        _center_mouse()
        main_module.run_frame(game, FRAME_DT)
        assert save_screenshot(game.screen, "tc4_iso_move_cursor.png").exists()
