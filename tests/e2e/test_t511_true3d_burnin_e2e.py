"""T5-11 colormap burnin 全图真链 E2E（docs/TRUE3D_DESIGN_20261209.md §8）：

官方 TerrainColorMap::burnInShadows 产物（terrtxm2.cpp:960 `<mission>.burnin`
缓存语义）→ 零售 jpg 实证 = 阴影/光照烧入的地形全图纹理（T5-5「简报图」判定
勘误）→ base pass 全图 UV（1/tiles_per_side + crop 偏移）替代 biome sheet 近似。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import load_mission_pak, load_mission_water
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.scene3d import GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t511"
FRAME_DT = 1 / 60
_REAL_ROOT = default_pack_root()

pytestmark = [
    pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）"),
    pytest.mark.skipif(GLScene.create(SCREEN_SIZE) is None, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa）"),
]


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def _readback(renderer: Renderer3D) -> pygame.Surface:
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    return pygame.transform.flip(image, False, True)


@pytest.fixture()
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 战局 + mission_name → burnin 全图 base 纹理链全开。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "missions"
    mission = load_mission_pak(missions_dir / "mc2_m04.pak")
    water = load_mission_water(missions_dir / "mc2_m04.fit")
    built = build_battle_from_mission_pak(
        missions_dir / "mc2_m04.pak",
        missions_dir / "mc2_m04.fit",
        _REAL_ROOT / "Data" / "Objects" / "object2.pak",
    )
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    game = main_module.create_game(
        screen,
        service=built.service,
        asset_pack=pack,
        projection="true3d",
        mission_terrain=mission,
        water_params=water,
        mission_crop=built.crop_origin,
        mission_name="mc2_m04",  # T5-11 burnin 全图链开关
    )
    return game


class TestT511BurninBase:
    """T5-11 DOD：burnin base 接管 + 全图 UV 口径 + 城镇全景目检产物。"""

    def test_burnin_base_active(self, m04_game: main_module.Game) -> None:
        """结构钉：base 纹理 = burnin 全图（非 tile 面）+ UV = 1/119 + crop 偏移。"""
        game = m04_game
        for _ in range(3):
            pygame.mouse.set_pos(game.screen.get_width() // 2, game.screen.get_height() // 2)
            main_module.run_frame(game, FRAME_DT)
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        grass, _road, _water, uv_per_tile, uv_origin = renderer._terrain_textures()
        assert grass.get_size() == (1536, 1536), "base 非 burnin 全图（m04 1536² 真源未接管）"
        assert uv_per_tile == pytest.approx(1.0 / 119.0)  # m04 全图 119 tile
        assert uv_origin == pytest.approx((24 / 119, 13 / 119))  # crop 偏移原点（u=col, v=row）

    def test_town_overview_screenshot(self, m04_game: main_module.Game) -> None:
        """城镇全景截图（uat_t511）：burnin 阴影/纹理观感人工终审产物。"""
        game = m04_game
        # 对焦 m04 城镇（T5-10 取景点——目标墙区）
        game.camera.x = 752 - game.screen.get_width() / 2
        game.camera.y = 1008 - game.screen.get_height() / 2
        for _ in range(3):
            pygame.mouse.set_pos(game.screen.get_width() // 2, game.screen.get_height() // 2)
            main_module.run_frame(game, FRAME_DT)
        surface = _readback(game.renderer)
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / "t511_town_burnin.png"
        pygame.image.save(surface, str(path))
        assert path.stat().st_size > 0
        # 地形已接管画面（多样本色彩差异 > 纯色清屏）
        samples = {surface.get_at((x, y))[:3] for x in range(200, 1000, 100) for y in range(120, 700, 100)}
        assert len(samples) >= 8, "地形未入画（画面近纯色）"
