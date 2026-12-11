"""T5-1c-2 真 3D per-quad 真链纹理 E2E（docs/TRUE3D_DESIGN_20261209.md §8/T5-1c-2）：

mc2_m04 pak + 官方 textures.fit/txm 链 → mission_terrain_atlas 图集接管全部
非水面 tile（terrain_atlas_active 旗标）→ 截图人工终审（官方过渡块 = 城镇
水泥砖 + 道路覆盖合成纹理，官方 calcTransitions 直源观感）。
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
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t51"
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
    """standalone FBO readback → pygame 面（GL 原点左下翻转）。"""
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    return pygame.transform.flip(image, False, True)


@pytest.fixture()
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 pak 战局（官方真链资产齐备）→ true3d 组合根全链。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "Missions"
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
    )
    # 相机对准玩家群（t41 同口径——水域大区会以浅色水面 alpha 覆盖近景）
    players = [u for u in game.service.mechs.values() if u.alive]
    assert players, "m04 战局无存活玩家单位"
    anchor = players[0]
    game.camera.x = anchor.x - game.screen.get_width() / 2
    game.camera.y = anchor.y - game.screen.get_height() / 2
    return game


class TestTrue3dTxmChain:
    """T5-1c-2 DOD：图集链接管 + run_frame 全管线 + 官方纹理观感取证。"""

    def test_atlas_chain_active_and_screenshot(self, m04_game: main_module.Game) -> None:
        """图集链激活 + 全管线不炸 + 截图（城镇砖石/道路非草地绿）。"""
        game = m04_game
        assert isinstance(game.renderer, Renderer3D)
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        assert game.renderer.terrain_atlas_active, "真链图集未接管（回退 biome 了）"
        surface = _readback(game.renderer)
        assert save_screenshot(surface, "t51_true3d_txm_terrain.png").exists()
        # 城镇地形（水泥砖灰 + 道路深灰）为主色——草地绿像素占比低
        samples = [_pixel(surface, x, y) for x in range(100, 1000, 20) for y in range(60, 700, 20)]
        greenish = sum(1 for r, g, b in samples if g > r + 20 and g > b + 20)
        assert greenish < len(samples) // 4, f"画面仍以草地绿为主（greenish={greenish}/{len(samples)}）"
        # 官方过渡块观感：画面色彩多样（砖石灰阶 + 道路 + 水域）
        assert len(set(samples)) >= 12, "地形纹理单一（图集取样失败）"

    def test_water_pass_still_renders(self, m04_game: main_module.Game) -> None:
        """水面 pass 与图集地形共存（T4-5 渐变 + 半透明叠加不回归）。"""
        game = m04_game
        main_module.run_frame(game, FRAME_DT)
        surface = _readback(game.renderer)
        assert save_screenshot(surface, "t51_true3d_water.png").exists()


def _pixel(surface: pygame.Surface, x: int, y: int) -> tuple[int, int, int]:
    return surface.get_at((x, y))[:3]
