"""T3-3 效果层 E2E（docs/TRUE3D_DESIGN_20261209.md §5/T3-3 DOD）：真实包 mc2_m04
→ 源码机制水面（fit [Water] 参数 + pak water&1 旗标子集 + frameCos 波动）+
Scorch 贴花贴地 + 粒子 billboard 同框目检产物。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import WaterParams, load_mission_pak, load_mission_water
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, GLScene, TerrainMesh, water_wave_z

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t33"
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


def _readback_surface(scene: GLScene) -> pygame.Surface:
    data = scene.read_pixels(components=3)
    image = pygame.image.frombuffer(data, scene.size, "RGB")
    return pygame.transform.flip(image, False, True)


def _pixel(surface: pygame.Surface, x: int, y: int) -> tuple[int, int, int]:
    return surface.get_at((x, y))[:3]


def _clamped(x: int, y: int) -> tuple[int, int]:
    """采样坐标钳屏界（world_to_screen 期望位 ±30 窗可越出屏缘）。"""
    return (max(0, min(SCREEN_SIZE[0] - 1, x)), max(0, min(SCREEN_SIZE[1] - 1, y)))


class TestT33EffectsRealAssets:
    """T3-3 DOD：真实包效果层目检产物（水面/贴花/billboard）。"""

    @pytest.fixture()
    def m04_scene(self, screen: pygame.Surface) -> tuple[GLScene, Camera3D, TerrainMesh, MC2AssetPack, WaterParams]:
        """mc2_m04.pak 地形 + 水面子集 + fit [Water] 参数 + 深水区相机目标。"""
        assert _REAL_ROOT is not None
        missions_dir = _REAL_ROOT / "Data" / "missions"
        mission = load_mission_pak(missions_dir / "mc2_m04.pak")
        water = load_mission_water(missions_dir / "mc2_m04.fit")
        grid = mission.terrain
        side = grid.vertices_per_side
        import numpy as np

        vertices = np.zeros((side, side), dtype=np.float32)
        for row in range(side):
            for col in range(side):
                vertices[row, col] = grid.tiles[min(row, side - 2)][min(col, side - 2)].elevation
        water_tiles = frozenset(
            (col, row) for row, row_tiles in enumerate(grid.tiles) for col, tile in enumerate(row_tiles) if tile.water
        )
        assert len(water_tiles) > 5000  # m04 实测 ~7500 tile 水域（pak water&1 直源）
        mesh = TerrainMesh.from_world_heights(vertices, water_tiles=water_tiles)
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        grass = pack.biome_sheet("grass")
        assert grass is not None
        grass_block = grass.subsurface((0, 0, 64, 64)).copy()
        water_frames = pack.ground_pool("water")
        assert water_frames, "真实包 water 纹理帧池缺失"
        gl = GLScene.create(SCREEN_SIZE)
        assert gl is not None
        gl.upload_terrain(mesh, grass_block, grass_block, water_surfaces=water_frames[:4])
        # 深水区相机目标：中心附近水域 tile（地形低于水面-浅水层 → 全水面视场）
        target: tuple[float, float] | None = None
        for row in range(side // 2, side - 1):
            for col in range(side // 2, side - 1):
                if (col, row) in water_tiles and all(
                    vertices[row + dy, col + dx] < water.elevation_wu - 20.0 for dy in (0, 1) for dx in (0, 1)
                ):
                    target = (col * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2, row * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2)
                    break
            if target is not None:
                break
        assert target is not None, "m04 中心区无深水 tile"
        camera = Camera3D(SCREEN_SIZE)
        camera.target = target
        return gl, camera, mesh, pack, water

    def test_m04_water_plane_wave_frames(self, m04_scene: tuple) -> None:
        """水面 pass：fit 参数直源平面 + frameCos 波动 + 帧池纹理循环（源码机制截图目检）。"""
        gl, camera, _mesh, _pack, water = m04_scene
        shots: list[Path] = []
        for frame, elapsed in ((0, 0.0), (2, 4.5)):
            plane, wave = water_wave_z(
                elevation_wu=water.elevation_wu,
                frequency=water.frequency,
                amplitude_wu=water.amplitude_wu,
                elapsed_s=elapsed,
            )
            gl.render_frame()
            gl.render_terrain(camera)
            gl.render_water(camera, plane_z=plane, wave_z=wave, frame=frame)
            shots.append(save_screenshot(_readback_surface(gl), f"t33_m04_water_frame{frame}.png"))
        assert all(p.exists() for p in shots)
        surface = pygame.image.load(str(shots[0]))
        # 像素断言：视场中心水域 tile 蓝色主导（水面 alpha 混合后仍蓝相）
        blue_hits = sum(
            1
            for x in range(200, 440, 20)
            for y in range(160, 320, 20)
            if _pixel(surface, x, y)[2] > _pixel(surface, x, y)[0]
        )
        assert blue_hits > 45  # 视场主体为水面（T3-5 提亮后蓝相判定阈值校准留痕）

    def test_m04_decal_billboard_combined(self, m04_scene: tuple) -> None:
        """贴花 + billboard 同框：Scorch 贴花贴岸地 + 黄色 tracer 面片（目检产物）。"""
        gl, camera, mesh, pack, water = m04_scene
        plane = water.elevation_wu * 0.25
        # Scorch 贴花：官方 64Overlays 资产（原版 crater feet*.tga 缺失——资产替换留痕）
        decal = pack.crater_overlay(7, 32)
        assert decal is not None
        # 贴花贴干岸（源码序实证：贴花属地形 pass → 水面 alpha 覆盖水下贴花——
        # 旧序贴花后画于水面之上为误复刻）。深水目标邻近无干岸（实测最近 +160px
        # 出视野）→ 相机迁岸线：2×2 邻域全干陆 tile 取景。
        missions_dir = _REAL_ROOT / "Data" / "missions"
        mission = load_mission_pak(missions_dir / "mc2_m04.pak")
        grid = mission.terrain
        side = grid.vertices_per_side
        water_tiles = frozenset(
            (col, row) for row, row_tiles in enumerate(grid.tiles) for col, tile in enumerate(row_tiles) if tile.water
        )
        import numpy as np

        vertices = np.zeros((side, side), dtype=np.float32)
        for row in range(side):
            for col in range(side):
                vertices[row, col] = grid.tiles[min(row, side - 2)][min(col, side - 2)].elevation
        shore: tuple[float, float] | None = None
        for row in range(side // 2, side - 2):
            for col in range(side // 2, side - 2):
                block = [(col + dx, row + dy) for dx in (0, 1) for dy in (0, 1)]
                # 高于水面 ≤150wu（lookAt 锚 z=0：地表过高 → billboard 投影出屏顶——
                # 实测 280wu 岸 tile 地表 y≈−28 出屏留痕）
                if all(
                    t not in water_tiles and water.elevation_wu <= vertices[t[1], t[0]] <= water.elevation_wu + 150.0
                    for t in block
                ):
                    shore = (col * TERRAIN_TILE_PX + TERRAIN_TILE_PX, row * TERRAIN_TILE_PX + TERRAIN_TILE_PX)
                    break
            if shore is not None:
                break
        assert shore is not None, "m04 中心区无 2×2 干岸块"
        camera.target = shore
        tx, ty = shore
        decal_center = (tx + 8.0, ty + 8.0)  # 相机目标右下（tile 对角内，全干陆）
        gl.upload_decal(decal, decal_center, size_px=32.0, rotation_deg=30.0)
        gl.render_frame()
        gl.render_terrain(camera)
        # 贴花属地形 pass（quad.cpp:290-299 MC2_ISCRATERS 在 :753 水面提交前）——
        # T3-5 终审轮序修正：地形 → 贴花 → 水面 → 特效。
        gl.render_decals(camera)
        gl.render_water(camera, plane_z=plane, wave_z=0.0)
        gl.render_billboard(
            camera,
            # billboard 挂目标点地表 +6（dz>12 投影出屏顶——lookAt 锚 z=0 实测留痕）
            (tx, ty, mesh.height_at(tx, ty) + 6.0),
            size_px=18.0,
            color=(1.0, 0.85, 0.2, 1.0),
        )
        surface = _readback_surface(gl)
        assert save_screenshot(surface, "t33_m04_decal_billboard.png").exists()
        # billboard / 贴花：world_to_screen 动态期望位（提亮 + 干岸搜索后位置可变——
        # 固定屏偏窗失准 T3-5 终审轮留痕）
        yellow_hits = 0
        for dx in range(-30, 31, 2):
            for dy in range(-30, 31, 2):
                sx, sy = camera.world_to_screen((tx, ty, mesh.height_at(tx, ty) + 6.0))
                r, g, b = _pixel(surface, *_clamped(int(sx) + dx, int(sy) + dy))
                if r > 180 and g > 140 and b < 120:
                    yellow_hits += 1
        assert yellow_hits >= 3, "billboard tracer 未命中视场"
        dark_hits = 0
        for dx in range(-28, 29, 2):
            for dy in range(-28, 29, 2):
                sx, sy = camera.world_to_screen((*decal_center, mesh.height_at(*decal_center)))
                if sum(_pixel(surface, *_clamped(int(sx) + dx, int(sy) + dy))) < 260:
                    dark_hits += 1
        assert dark_hits >= 3, "Scorch 贴花未命中视场"
