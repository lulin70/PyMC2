"""T3-1 真 3D 地形 E2E（docs/TRUE3D_DESIGN_20261209.md §5/T3-1 DOD）：真实包纹理
（biome grass 裁块 + cement_1 道路）+ 顶点高程网格 → 3D 截图 + 2D/3D 同布局并排
目检产物。无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import MAP_TILES
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, GLScene, TerrainMesh
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t31"
FRAME_DT = 1 / 60
_REAL_ROOT = default_pack_root()

pytestmark = [
    pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）"),
    pytest.mark.skipif(GLScene.create(SCREEN_SIZE) is None, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa）"),
]


def _terrain_grid() -> list[list[int]]:
    """同布局构局（2D/3D 并排共用）：缓丘带（P1-A 同构）+ 中央横向道路带。"""
    rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
    for col in range(MAP_TILES):
        rows[10][col] = 2
        rows[11][col] = 2  # 北部台地
    for dy in (0, 1, 2):
        for dx in range(6):
            x, y = 20 + dx, 28 + dy
            if x < MAP_TILES and y < MAP_TILES:
                rows[y][x] = 3  # 中部丘陵
    return rows


def _road_tiles() -> frozenset[tuple[int, int]]:
    return frozenset((col, 20) for col in range(4, 36))  # 横贯道路（cement）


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


def _pack_textures(pack: MC2AssetPack) -> tuple[pygame.Surface, pygame.Surface]:
    """官方纹理源（T3-1 实证口径）：草地 = biome_sheet("grass") 左上 64×64 裁块；
    道路 = pack._ground_tiles["cement_1"]（37 键探针无直接 grass tile——留痕）。"""
    sheet = pack.biome_sheet("grass")
    assert sheet is not None, "真实包 biome grass 缺失"
    grass = sheet.subsurface((0, 0, 64, 64)).copy()
    road = pack._ground_tiles["cement_1"]
    assert road is not None, "真实包 cement_1 缺失"
    return grass, road


def _render_3d(scene: GLScene, camera: Camera3D) -> pygame.Surface:
    """地形一帧 → 屏幕方向 Surface（GL 原点左下 → 垂直翻转）。"""
    scene.render_frame()
    scene.render_terrain(camera)
    data = scene.read_pixels(components=3)
    image = pygame.image.frombuffer(data, scene.size, "RGB")
    return pygame.transform.flip(image, False, True)  # readback 行序自底向上


def _sample_colors(surface: pygame.Surface) -> tuple[int, int]:
    """栅格采样：地形覆盖（非清屏底色）与道路灰调（r≈g≈b）像素计数。

    判据留痕：alt=300 源码海拔后视野 ≈6.8 tile，mipmap 三线性把 grass crop 的
    绿斑混合成均值橄榄绿（g≈r）→ 旧 g>r+10 判据失效（历史 bug）。T3-5 终审轮：
    Lambert 校准提亮（TERRAIN_AMBIENT=1.1）→ cement 120×1.81≈217 钳出旧上界
    200 → 上界放开。T5-8 官方标定（Cameras.fit ambient 0x1f/light 0xff）→
    cement 120×0.479≈57 → 灰调阈值 r>40（只防彩色纹理误入，非亮度判据）。"""
    pygame.display.set_mode(SCREEN_SIZE)  # subsurface 采样需视频面就绪
    clear = (41, 64, 36)
    scaled = pygame.transform.smoothscale(surface, (320, 180))
    covered = road_count = 0
    for x in range(320):
        for y in range(180):
            r, g, b, *_ = scaled.get_at((x, y))
            if (r, g, b) != clear:
                covered += 1
            if abs(r - g) < 12 and abs(g - b) < 12 and r > 40:
                road_count += 1
    return covered, road_count


class TestT31True3DTerrain:
    """T3-1 DOD：3D 地形截图 + 2D/3D 同布局并排（人工目检产物）。"""

    def test_3d_terrain_screenshot(self, screen: pygame.Surface) -> None:
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        grass, road = _pack_textures(pack)
        grid = main_module.MutableElevationGrid(_terrain_grid())
        mesh = TerrainMesh.from_elevation(grid, road_tiles=_road_tiles())
        assert mesh.tile_count(road=True) == 32  # 道路带全入道路子集
        scene = GLScene.create(SCREEN_SIZE)
        assert scene is not None
        scene.upload_terrain(mesh, grass, road)
        camera = Camera3D(SCREEN_SIZE)
        camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        surface = _render_3d(scene, camera)
        covered, road_count = _sample_colors(surface)
        assert covered > 50000, f"地形覆盖不足：{covered}/57600"
        assert road_count > 50, f"道路纹理未命中：{road_count}/57600"
        assert save_screenshot(surface, "t31_3d_terrain.png").exists()

    def test_2d_3d_side_by_side(self, screen: pygame.Surface) -> None:
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        grass, road = _pack_textures(pack)
        rows = _terrain_grid()
        # 2D：经典 isometric 渲染（同布局构局）
        battle = BattleService(elevation=main_module.MutableElevationGrid(rows))
        game = main_module.create_game(screen, service=battle, asset_pack=pack, projection="isometric")
        main_module.run_frame(game, FRAME_DT)
        assert game.screen is not None
        # 3D：同构局 + 同纹理源
        mesh = TerrainMesh.from_elevation(main_module.MutableElevationGrid(rows), road_tiles=_road_tiles())
        scene = GLScene.create(SCREEN_SIZE)
        assert scene is not None
        scene.upload_terrain(mesh, grass, road)
        camera = Camera3D(SCREEN_SIZE)
        camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        view_3d = _render_3d(scene, camera)
        # 并排拼接（同高：2D | 3D）
        combo = pygame.Surface((SCREEN_SIZE[0] * 2, SCREEN_SIZE[1]))
        combo.blit(game.screen, (0, 0))
        combo.blit(view_3d, (SCREEN_SIZE[0], 0))
        assert save_screenshot(combo, "t31_2d_3d_side_by_side.png").exists()
