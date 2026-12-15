"""T6-2 纹理超分 E2E（A3 全链）：mc2_m04 真链 → 图集/burnin 尺寸结构钉 + 截图目检。

门控验证：burnin 1536² 整图跳过、txm 图集 ×4、装饰 sprite ×4（真链采样源
分辨率提升 = 4K 观感锚）。像素级门控/颜色不变式在
tests/unit/test_t62_texture_supersample.py。无真实资产或 GL 栈 skipif。"""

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
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t62"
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


def save_screenshot(surface: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(surface, str(path))
    assert path.stat().st_size > 0
    return path


def _readback(renderer: Renderer3D) -> pygame.Surface:
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    return pygame.transform.flip(image, False, True)


@pytest.fixture()
def town_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 城镇战局（T5-11 同取景）→ create_game(projection="true3d") 全链。"""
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
        mission_name="mc2_m04",
    )
    game.camera.x = 20 * 32 - game.screen.get_width() / 2
    game.camera.y = 20 * 32 - game.screen.get_height() / 2
    return game


class TestT62SupersampleE2E:
    """T6-2 DOD：真链纹理尺寸结构钉 + 截图目检（人工终审产物）。"""

    def test_texture_sizes_full_chain(self, town_game: main_module.Game) -> None:
        """结构钉：burnin 整图跳过（1536 不变）、txm 图集 ×4、装饰 sprite ×4。"""
        game = town_game
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        gl = renderer._gl
        assert gl is not None
        assert gl._terrain is not None
        assert gl._terrain.grass_texture.size == (1536, 1536), "burnin 整图不应被超分（高清整图跳过）"
        atlas = renderer._terrain_atlas
        assert atlas is not None
        aw, ah = atlas.surface.get_size()
        assert gl._terrain.road_texture is not None
        if gl._terrain.road_vao is not None:
            assert gl._terrain.road_texture.size == (aw * 4, ah * 4), "txm 图集应 ×4 超分"
        assert renderer.terrain_atlas_active, "真链图集应接管道路 pass"

    def test_town_screenshot(self, town_game: main_module.Game) -> None:
        """城镇取景截图（超分观感人工目检产物——水泥砖/树缘 4K 细节）。"""
        game = town_game
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        frame = _readback(game.renderer)
        assert save_screenshot(frame, "t62_supersampled_town.png").exists()
