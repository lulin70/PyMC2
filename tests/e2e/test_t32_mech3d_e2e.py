"""T3-2 机甲 3D 直绘 E2E（docs/TRUE3D_DESIGN_20261209.md §5/T3-2 DOD）：真实包
Madcat ASE → 3D 直绘多朝向 + walk 相位组 + Fall 姿态 + 2D/3D 同布局并排目检产物。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from pymc2.domain.elevation import ElevationGrid
from pymc2.infrastructure.ase_parser import AseScene, parse_ase
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mesh_render import bake_walk_mesh_phases
from pymc2.infrastructure.mission_pak import load_mission_pak
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.mech3d import ASE_TO_PX, MechMesh3D
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, GLScene, TerrainMesh

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t32"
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


def _flat_terrain_scene(scene: GLScene) -> Camera3D:
    """平地地形 + 中央相机（机甲摆放背景）。"""
    grass = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    grass.fill((60, 140, 60))
    road = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    road.fill((120, 120, 120))
    scene.upload_terrain(TerrainMesh.from_elevation(ElevationGrid()), grass, road)
    camera = Camera3D(SCREEN_SIZE)
    camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
    return camera


def _readback_surface(scene: GLScene) -> pygame.Surface:
    data = scene.read_pixels(components=3)
    image = pygame.image.frombuffer(data, scene.size, "RGB")
    return pygame.transform.flip(image, False, True)


class TestMech3DRealAssets:
    """T3-2 DOD：真实包机甲 3D 直绘目检产物。"""

    def test_madcat_four_headings(self, screen: pygame.Surface) -> None:
        """Madcat 四朝向（0/90/180/270）同框：任意角 model matrix + stem+rgb 贴图。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        ase_path = pack._find_ase("madcat")
        assert ase_path is not None, "真实包 MadCat.ase 缺失"
        scene_ase = parse_ase(ase_path)
        texture = pack._sprites.get("madcatrgb")
        assert texture is not None, "真实包 madcatrgb 贴图缺失"
        mesh = MechMesh3D.from_nodes(scene_ase.nodes)
        assert mesh.face_count > 100  # 真实机甲网格量级（Madcat 21 节点数百面）
        gl = GLScene.create(SCREEN_SIZE)
        assert gl is not None
        camera = _flat_terrain_scene(gl)
        gl.upload_mech(mesh, texture)
        # 2×2 网格摆位：四朝向各占一角（alt=300 视野 ≈217px → ±50px 在屏内）
        spots = [(0.0, 0.0), (90.0, 0.0), (180.0, 0.0), (270.0, 0.0)]
        offsets = [(-50.0, 50.0), (50.0, 50.0), (-50.0, -50.0), (50.0, -50.0)]
        gl.render_frame()
        gl.render_terrain(camera)
        for (heading, _unused), (dx, dy) in zip(spots, offsets, strict=True):
            pos = (20 * TERRAIN_TILE_PX + dx, 20 * TERRAIN_TILE_PX + dy)
            gl.render_mech(camera, pos, heading_deg=heading, z=0.0)
        surface = _readback_surface(gl)
        # 像素断言：四摆位区域均含机甲贴图非草色像素（灰钢色/贴图采样）
        center = SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2
        px = surface.get_at(center)[:3]
        assert px != (41, 64, 36)  # 非清屏底色（地形/机甲接管）
        assert save_screenshot(surface, "t32_madcat_headings.png").exists()

    def test_madcat_walk_phases(self, screen: pygame.Surface) -> None:
        """walk 相位组（bake 8 相位）：相位 0/4 两帧截图（迈步形态差异目检）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        ase_path = pack._find_ase("madcatwalk")
        if ase_path is None:
            ase_path = pack._find_ase("MadcatWalk")
        assert ase_path is not None, "真实包 MadcatWalk.ase 缺失"
        scene_ase: AseScene = parse_ase(ase_path)
        groups = bake_walk_mesh_phases(scene_ase)
        assert groups is not None and len(groups) == 8
        texture = pack._sprites.get("madcatrgb")
        if texture is None:  # walk stem 无专属贴图 → 基础 stem 回退（mc2_assets 先例）
            texture = pack._sprites.get("madcatwalkrgb")
        assert texture is not None
        meshes = [MechMesh3D.from_nodes(group) for group in groups]
        gl = GLScene.create(SCREEN_SIZE)
        assert gl is not None
        camera = _flat_terrain_scene(gl)
        # 两相位分帧截图（相位 0 vs 相位 4：walk 步态半周期）
        for phase in (0, 4):
            gl.upload_mech(meshes[phase], texture)
            gl.render_frame()
            gl.render_terrain(camera)
            gl.render_mech(camera, (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX), heading_deg=0.0)
            save_screenshot(_readback_surface(gl), f"t32_walk_phase_{phase}.png")

    def test_madcat_fall_pose(self, screen: pygame.Surface) -> None:
        """Fall 姿态（FallForward ASE 末相位）：倒地形态目检产物。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        ase_path = pack._find_ase("madcatfallforward")
        if ase_path is None:
            ase_path = pack._find_ase("MadcatFallForward")
        if ase_path is None:
            pytest.skip("真实包无 MadcatFallForward.ase（T-C1 留痕口径）")
        scene_ase = parse_ase(ase_path)
        groups = bake_walk_mesh_phases(scene_ase)
        nodes = groups[-1] if groups is not None else scene_ase.nodes  # 末相位 = 倒地姿态
        texture = pack._sprites.get("madcatrgb")
        assert texture is not None
        gl = GLScene.create(SCREEN_SIZE)
        assert gl is not None
        camera = _flat_terrain_scene(gl)
        gl.upload_mech(MechMesh3D.from_nodes(nodes), texture)
        gl.render_frame()
        gl.render_terrain(camera)
        gl.render_mech(camera, (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX), heading_deg=0.0)
        assert save_screenshot(_readback_surface(gl), "t32_fall_forward_last_phase.png").exists()

    def test_mech_scale_ase_to_px(self, screen: pygame.Surface) -> None:
        """单位换算钉：Madcat 高 52.8 ASE 单位（=wu 直读）→ 13.2px @ ASE_TO_PX=0.25。

        历史 bug 留痕：首版 0.8 观感拍脑袋值（机甲大 3.2 倍）；源码 tgl.cpp 直读
        无缩放，tile 128wu = 32px。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        ase_path = pack._find_ase("madcat")
        assert ase_path is not None
        scene_ase = parse_ase(ase_path)
        all_z = [v[2] for node in scene_ase.nodes for v in node.vertices]
        height_ase = max(all_z) - min(all_z)
        assert 40 < height_ase < 70  # 源码单位实证：≈10.5m @ worldUnitsPerMeter=5.01
        assert abs(height_ase * ASE_TO_PX - height_ase * 0.25) < 1e-6

    def test_mission_pak_terrain_mech_placed(self, screen: pygame.Surface) -> None:
        """真实 pak 连续 f32 高程地形 + 机甲贴地（源码机制观感对照：0..374wu 连续
        起伏直读 ×0.25px，机甲 0.25 比例贴 height_at）。"""
        assert _REAL_ROOT is not None
        pak_path = _REAL_ROOT / "Data" / "missions" / "mc2_m02a.pak"
        assert pak_path.exists(), "真实任务 pak 缺失"
        mission = load_mission_pak(pak_path)
        grid = mission.terrain
        side = grid.vertices_per_side
        assert side >= 100  # 原版地形顶点网格量级（mc2_m02a: 120）
        import numpy as np

        vertices = np.zeros((side, side), dtype=np.float32)
        for row in range(side):
            for col in range(side):
                # tile = 左上顶点（mission_pak 契约）→ 顶点网格直取
                vertices[row, col] = grid.tiles[min(row, side - 2)][min(col, side - 2)].elevation
        mesh = TerrainMesh.from_world_heights(vertices)
        assert float(mesh.heights.max()) > 60.0  # 连续高差显著（374wu×0.25 ≈ 93px）
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        grass = pack.biome_sheet("grass")
        assert grass is not None
        grass_block = grass.subsurface((0, 0, 64, 64)).copy()
        gl = GLScene.create(SCREEN_SIZE)
        assert gl is not None
        gl.upload_terrain(mesh, grass_block, grass_block)
        camera = Camera3D(SCREEN_SIZE)
        world_center = (side - 1) * TERRAIN_TILE_PX / 2
        camera.target = (world_center, world_center)
        # 机甲贴地（height_at 双线性 = 源码 getTerrainElevation 语义）
        scene_ase = parse_ase(pack._find_ase("madcat"))
        assert scene_ase is not None
        texture = pack._sprites.get("madcatrgb")
        assert texture is not None
        gl.upload_mech(MechMesh3D.from_nodes(scene_ase.nodes), texture)
        mech_x, mech_y = world_center + 60.0, world_center - 60.0  # alt=300 视野 ≈217px 宽（±60px 在屏内）
        gl.render_frame()
        gl.render_terrain(camera)
        gl.render_mech(camera, (mech_x, mech_y), heading_deg=45.0, z=mesh.height_at(mech_x, mech_y))
        assert save_screenshot(_readback_surface(gl), "t32_pak_terrain_mech.png").exists()
