"""T3-5 验收波 E2E（docs/TRUE3D_DESIGN_20261209.md §5/T3-5 DOD）：全特性同框
（水域 + 机甲 walk 相位 ×2 + Scorch 贴花 + tracer billboard + HUD + 官方光标）+
T3-5 新交互链（滚轮 ×5 / 右键拖拽 / 视图预设）+ 2D/3D 同布局并排终审产物。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import MAP_TILES
from pymc2.infrastructure.ase_parser import parse_ase
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mesh_render import bake_walk_mesh_phases
from pymc2.infrastructure.mission_pak import WaterParams, load_mission_pak, load_mission_water
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.camera_keys import CameraKeys
from pymc2.presentation.mech3d import MechMesh3D
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, GLScene, TerrainMesh, water_wave_z
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t35"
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


def _readback_surface(scene: GLScene) -> pygame.Surface:
    data = scene.read_pixels(components=3)
    image = pygame.image.frombuffer(data, scene.size, "RGB")
    return pygame.transform.flip(image, False, True)


def _pixel(surface: pygame.Surface, x: int, y: int) -> tuple[int, int, int]:
    return surface.get_at((x, y))[:3]


def _clamped(x: int, y: int) -> tuple[int, int]:
    """采样坐标钳屏界（world_to_screen 期望位 ±30 窗可越出屏缘）。"""
    return (max(0, min(SCREEN_SIZE[0] - 1, x)), max(0, min(SCREEN_SIZE[1] - 1, y)))


def _hud_surface() -> pygame.Surface:
    """HUD 底板（屏幕空间 2D——底部面板 + 顶部提示条；T3-4 同口径）。"""
    hud = pygame.Surface(SCREEN_SIZE, pygame.SRCALPHA)
    hud.fill((0, 0, 0, 0))
    hud.fill((30, 32, 38, 230), pygame.Rect(0, SCREEN_SIZE[1] - 110, SCREEN_SIZE[0], 110))
    hud.fill((24, 26, 30, 200), pygame.Rect(0, 0, SCREEN_SIZE[0], 34))
    return hud


@pytest.fixture()
def m04_rig(
    screen: pygame.Surface,
) -> tuple[GLScene, Camera3D, TerrainMesh, MC2AssetPack, WaterParams, CameraKeys, list[MechMesh3D], object]:
    """mc2_m04 岸线取景（水陆同框）+ Madcat walk 相位网格 + 官方光标。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "missions"
    mission = load_mission_pak(missions_dir / "mc2_m04.pak")
    water = load_mission_water(missions_dir / "mc2_m04.fit")
    grid = mission.terrain
    side = grid.vertices_per_side
    vertices = np.zeros((side, side), dtype=np.float32)
    for row in range(side):
        for col in range(side):
            vertices[row, col] = grid.tiles[min(row, side - 2)][min(col, side - 2)].elevation
    water_tiles = frozenset(
        (col, row) for row, row_tiles in enumerate(grid.tiles) for col, tile in enumerate(row_tiles) if tile.water
    )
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
    # 岸线相机目标：陆地 tile（4 邻含水域、高出水面）→ 水陆同框 + 陆侧摆机甲/贴花
    target: tuple[float, float] | None = None
    for row in range(side // 2, side - 2):
        for col in range(side // 2, side - 2):
            if (col, row) in water_tiles or vertices[row, col] < water.elevation_wu:
                continue
            # 摆位 4 对角（mech ±30 / decal+25）均须陆 tile；水域须在相机前方
            # （北侧 1..3 tile——相机朝北，侧后方水域不入画实测留痕）
            diagonals = [(col + dx, row + dy) for dx in (-1, 1) for dy in (-1, 1)]
            water_ahead = sum((col + dx, row - dy) in water_tiles for dx in range(-2, 3) for dy in range(1, 4)) >= 8
            if all(d not in water_tiles for d in diagonals) and water_ahead:
                target = (col * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2, row * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2)
                break
        if target is not None:
            break
    assert target is not None, "m04 中心区无岸线 tile"
    camera = Camera3D(SCREEN_SIZE)
    camera.target = target
    # Madcat walk 相位 0/4（bake 8 相位组，T3-2 口径）
    ase_path = pack._find_ase("madcatwalk") or pack._find_ase("MadcatWalk")
    assert ase_path is not None, "真实包 MadcatWalk.ase 缺失"
    groups = bake_walk_mesh_phases(parse_ase(ase_path))
    assert groups is not None and len(groups) == 8
    meshes = [MechMesh3D.from_nodes(group) for group in groups[:8:4]]  # 相位 0/4
    texture = pack._sprites.get("madcatrgb") or pack._sprites.get("madcatwalkrgb")
    assert texture is not None, "真实包 madcatrgb 贴图缺失"
    cursor = pack.move_cursor_frame(32)
    assert cursor is not None, "官方 walk 光标（cursors.fit Cursor0）缺失"
    gl.upload_cursor(cursor, size=(32.0, 32.0), hotspot=(16.0, 16.0))
    return gl, camera, mesh, pack, water, CameraKeys(), meshes, texture


def _tile_of(mesh: TerrainMesh, x: float, y: float) -> tuple[int, int]:
    return (int(x // TERRAIN_TILE_PX), int(y // TERRAIN_TILE_PX))


class TestT35Acceptance:
    """T3-5 DOD：全特性同框 + 新交互链 + 2D/3D 并排（人工终审产物）。"""

    def test_full_feature_same_frame(self, m04_rig: tuple) -> None:
        """全特性同框：水域 + 机甲 ×2 + 贴花 + billboard + HUD + 光标（一帧全特性）。"""
        gl, camera, mesh, _pack, water, _keys, meshes, texture = m04_rig
        tx, ty = camera.target
        plane, wave = water_wave_z(water.elevation_wu, water.frequency, water.amplitude_wu, elapsed_s=0.0)
        # 摆位全在陆侧（tile 非水域；alt=300 ~5.4 屏 px/world px → ±30 world ≈ ±162 px 屏内）
        mech_a = (tx + 30.0, ty - 30.0)
        mech_b = (tx - 30.0, ty - 30.0)
        assert _tile_of(mesh, *mech_a) not in mesh.water_tiles
        assert _tile_of(mesh, *mech_b) not in mesh.water_tiles
        decal = _pack.crater_overlay(7, 32)
        assert decal is not None
        decal_center = (tx + 25.0, ty + 25.0)
        gl.upload_decal(decal, decal_center, size_px=32.0, rotation_deg=30.0)
        # 基准帧（无机甲/billboard——机甲命中用差分判定；贴花=地形 pass 先于水面，
        # quad.cpp:290-299 → :753 提交序实证）
        gl.render_frame()
        gl.render_terrain(camera)
        gl.render_decals(camera)
        gl.render_water(camera, plane_z=plane, wave_z=wave, frame=0)
        base = _readback_surface(gl)
        # 全特性帧
        gl.render_frame()
        gl.render_terrain(camera)
        gl.render_decals(camera)
        gl.render_water(camera, plane_z=plane, wave_z=wave, frame=0)
        gl.upload_mech(meshes[0], texture)
        gl.render_mech(camera, mech_a, heading_deg=45.0, z=mesh.height_at(*mech_a) + 0.5)
        gl.upload_mech(meshes[1], texture)
        gl.render_mech(camera, mech_b, heading_deg=135.0, z=mesh.height_at(*mech_b) + 0.5)
        # billboard 挂目标点地表 +6（dz>12 投影出屏顶——lookAt 锚 z=0 平面实测留痕）
        bb_z = mesh.height_at(tx, ty) + 6.0
        gl.render_billboard(camera, (tx, ty, bb_z), size_px=18.0, color=(1.0, 0.85, 0.2, 1.0))
        gl.upload_hud(_hud_surface())
        gl.render_hud()
        gl.render_cursor(SCREEN_SIZE[0] / 2, SCREEN_SIZE[1] / 2)
        surface = _readback_surface(gl)
        assert save_screenshot(surface, "t35_full_features.png").exists()
        cx, cy = SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2
        # 水域：视场内蓝相像素（岸线另一侧）
        blue_hits = sum(
            1
            for x in range(200, 1080, 20)
            for y in range(120, 700, 20)
            if _pixel(surface, x, y)[2] > _pixel(surface, x, y)[0]
        )
        assert blue_hits > 10, "岸线取景未见水域"
        # 机甲/billboard/贴花：world_to_screen 动态期望位（地形高程移动透视投影心——
        # 固定屏偏窗失准实测留痕）+ 与基准帧差分
        for pos, name in ((mech_a, "mech_a"), (mech_b, "mech_b")):
            sx, sy = camera.world_to_screen((pos[0], pos[1], mesh.height_at(*pos)))
            mx, my = int(sx), int(sy)
            diff = sum(
                1
                for dx in range(-30, 31, 3)
                for dy in range(-30, 31, 3)
                if _pixel(surface, *_clamped(mx + dx, my + dy)) != _pixel(base, *_clamped(mx + dx, my + dy))
            )
            assert diff >= 5, f"{name} 未命中视场（screen={mx},{my} diff={diff}）"
        bx, by = camera.world_to_screen((tx, ty, bb_z))
        bxi, byi = int(bx), int(by)
        yellow_hits = sum(
            1
            for dx in range(-30, 31, 2)
            for dy in range(-30, 31, 2)
            if (lambda p: p[0] > 180 and p[1] > 140 and p[2] < 120)(_pixel(surface, *_clamped(bxi + dx, byi + dy)))
        )
        assert yellow_hits >= 3, f"billboard tracer 未命中视场（screen={bxi},{byi}）"
        dcx, dcy = camera.world_to_screen((*decal_center, mesh.height_at(*decal_center)))
        dxi, dyi = int(dcx), int(dcy)
        dark_hits = sum(
            1
            for dx in range(-28, 29, 2)
            for dy in range(-28, 29, 2)
            if sum(_pixel(surface, *_clamped(dxi + dx, dyi + dy))) < 260
        )
        assert dark_hits >= 3, f"Scorch 贴花未命中视场（screen={dxi},{dyi}）"
        # 官方光标（屏心稀疏十字）+ HUD 底板（T3-4 同判据）
        cursor_hits = 0
        for dx in range(-16, 17, 2):
            for dy in range(-16, 17, 2):
                r, g, b = _pixel(surface, cx + dx, cy + dy)
                if (
                    r + g + b < 150
                    or (b > 200 and g > 200)
                    or (abs(r - 228) < 20 and abs(g - 228) < 20 and abs(b - 228) < 20)
                ):
                    cursor_hits += 1
        assert cursor_hits >= 2, "官方光标未命中屏心"
        assert sum(_pixel(surface, cx, SCREEN_SIZE[1] - 60)) < 220, "HUD 底部面板未命中"

    def test_camera_interactions_acceptance(self, m04_rig: tuple) -> None:
        """T3-5 新交互链：滚轮 ×5 拉近 + 右键拖拽旋转 + 视图预设（取景变化产物）。"""
        gl, camera, _mesh, _pack, water, keys, _meshes, _texture = m04_rig
        plane, wave = water_wave_z(water.elevation_wu, water.frequency, water.amplitude_wu, elapsed_s=0.0)

        def snap(name: str) -> pygame.Surface:
            gl.render_frame()
            gl.render_terrain(camera)
            gl.render_water(camera, plane_z=plane, wave_z=wave, frame=0)
            gl.render_hud()
            surface = _readback_surface(gl)
            assert save_screenshot(surface, name).exists()
            return surface

        gl.upload_hud(_hud_surface())
        alt_before, yaw_before = camera.altitude, camera.yaw_deg
        before = snap("t35_view_before.png")
        for _ in range(3):  # 滚轮拉近 ×3（×5 档距——missiongui.cpp:3412-3419）
            keys.zoom_choice_in(camera, elapsed_ms=16.7)
        assert camera.altitude < alt_before - 20.0  # 5× 步距显著拉近
        keys.handle_camera_drag(camera, mouse_dx=40, mouse_dy=0)  # 右拖 → rotateRight
        assert camera.yaw_deg != yaw_before
        drag_yaw = camera.yaw_deg
        after = snap("t35_view_drag_zoom.png")
        diff = sum(
            1 for x in range(240, 1040, 40) for y in range(160, 720, 40) if _pixel(before, x, y) != _pixel(after, x, y)
        )
        assert diff > 30, "滚轮+拖拽后取景未变化"
        # 视图预设 F3 口径（camera_view_preset 直设 zoomValue/tiltValue 等价语义）
        keys.camera_view_preset(camera, 1, saved=(200.0, 60.0))
        assert abs(camera.altitude - 200.0) < 1e-6
        assert abs(camera.pitch_deg - 60.0) < 1e-6
        assert camera.yaw_deg == drag_yaw  # 预设不动 yaw（源码 setCameraView 只设 alt/tilt）
        snap("t35_view_preset.png")

    def test_2d_3d_side_by_side(self, screen: pygame.Surface) -> None:
        """2D/3D 同布局并排终审大图（t31 手法：经典 isometric 侧 + 真 3D 侧）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        grass = pack.biome_sheet("grass")
        assert grass is not None
        grass_block = grass.subsurface((0, 0, 64, 64)).copy()
        road = pack._ground_tiles["cement_1"]
        assert road is not None
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        for col in range(MAP_TILES):
            rows[10][col] = 2
            rows[11][col] = 2
        for dy in (0, 1, 2):
            for dx in range(6):
                x, y = 20 + dx, 28 + dy
                if x < MAP_TILES and y < MAP_TILES:
                    rows[y][x] = 3
        road_tiles = frozenset((col, 20) for col in range(4, 36))
        # 2D：经典 isometric 渲染（同布局构局）
        battle = BattleService(elevation=main_module.MutableElevationGrid(rows))
        game = main_module.create_game(screen, service=battle, asset_pack=pack, projection="isometric")
        main_module.run_frame(game, FRAME_DT)
        assert game.screen is not None
        # 3D：同构局 + 同纹理源
        mesh = TerrainMesh.from_elevation(main_module.MutableElevationGrid(rows), road_tiles=road_tiles)
        gl = GLScene.create(SCREEN_SIZE)
        assert gl is not None
        gl.upload_terrain(mesh, grass_block, road)
        camera = Camera3D(SCREEN_SIZE)
        camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        gl.render_frame()
        gl.render_terrain(camera)
        data = gl.read_pixels(components=3)
        image = pygame.image.frombuffer(data, gl.size, "RGB")
        view_3d = pygame.transform.flip(image, False, True)
        combo = pygame.Surface((SCREEN_SIZE[0] * 2, SCREEN_SIZE[1]))
        combo.blit(game.screen, (0, 0))
        combo.blit(view_3d, (SCREEN_SIZE[0], 0))
        assert save_screenshot(combo, "t35_2d_3d_side_by_side.png").exists()
        assert combo.get_size() == (SCREEN_SIZE[0] * 2, SCREEN_SIZE[1])
