"""T3-4 HUD 叠加 + 光标 E2E（docs/TRUE3D_DESIGN_20261209.md §5/T3-4 DOD）：真实包
mc2_m04 3D 视图 + 屏幕空间 HUD 面板叠加 + 官方 walk 光标 sprite（T-C4 图集链）
同框目检产物 + 键位驱动相机取景变化。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import load_mission_pak, load_mission_water
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.camera_keys import CameraKeys
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, GLScene, TerrainMesh, water_wave_z

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t34"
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


@pytest.fixture()
def m04_rig(screen: pygame.Surface) -> tuple[GLScene, Camera3D, MC2AssetPack, CameraKeys]:
    """mc2_m04 地形 + 水面 + 官方 walk 光标 + HUD 底板合成链。"""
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
    # 相机对准深水区（t33 同口径）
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
    cursor = pack.move_cursor_frame(32)
    assert cursor is not None, "官方 walk 光标（cursors.fit Cursor0）缺失"
    gl.upload_cursor(cursor, size=(32.0, 32.0), hotspot=(16.0, 16.0))  # T-C4 目标点居中口径
    return gl, camera, pack, CameraKeys()


def _hud_surface() -> pygame.Surface:
    """HUD 底板（屏幕空间 2D——底部面板 + 顶部提示条；全幅 alpha 透明主体）。"""
    hud = pygame.Surface(SCREEN_SIZE, pygame.SRCALPHA)
    hud.fill((0, 0, 0, 0))
    hud.fill((30, 32, 38, 230), pygame.Rect(0, SCREEN_SIZE[1] - 110, SCREEN_SIZE[0], 110))  # 底部指令面板
    hud.fill((24, 26, 30, 200), pygame.Rect(0, 0, SCREEN_SIZE[0], 34))  # 顶部提示条
    return hud


class TestT34HudCursorRealAssets:
    """T3-4 DOD：HUD 叠加 + 官方光标 sprite + 键位驱动相机目检产物。"""

    def test_m04_hud_cursor_combined(self, m04_rig: tuple) -> None:
        """同框截图：3D 水域地形 + HUD 底板 + 官方 walk 光标（热点居中）。"""
        gl, camera, _pack, _keys = m04_rig
        plane, wave = water_wave_z(50.0, 9.0, 2.0, elapsed_s=0.0)
        gl.render_frame()
        gl.render_terrain(camera)
        gl.render_water(camera, plane_z=plane, wave_z=wave, frame=0)
        gl.upload_hud(_hud_surface())
        gl.render_hud()
        gl.render_cursor(SCREEN_SIZE[0] / 2, SCREEN_SIZE[1] / 2)  # 屏心目标点
        surface = _readback_surface(gl)
        assert save_screenshot(surface, "t34_m04_hud_cursor.png").exists()
        cx, cy = SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2
        # 光标 sprite：官方 walk 光标为稀疏十字（黑点 + 青刻线 + 灰缘，T-C4 色键链）——
        # 32px 区域内命中非水色像素（暗主导或亮青/灰）
        cursor_hits = 0
        for dx in range(-16, 17, 2):
            for dy in range(-16, 17, 2):
                r, g, b = _pixel(surface, cx + dx, cy + dy)
                dark = r + g + b < 150  # 黑点
                bright_cyan = b > 200 and g > 200  # 青刻线 (151,235,255)
                gray = abs(r - 228) < 20 and abs(g - 228) < 20 and abs(b - 228) < 20  # 灰缘
                if dark or bright_cyan or gray:
                    cursor_hits += 1
        assert cursor_hits >= 2, "官方光标 sprite 未命中屏心区域"
        # HUD 底板：底部面板色命中（alpha 230 混合后仍暗主导）
        bar = _pixel(surface, cx, SCREEN_SIZE[1] - 60)
        assert sum(bar) < 220, "HUD 底部面板未命中"

    def test_camera_keys_change_view(self, m04_rig: tuple) -> None:
        """键位驱动相机：SHIFT+← 累进旋转 + 滚动键平移 → 取景变化（截图对比产物）。"""
        gl, camera, _pack, keys = m04_rig
        plane, wave = water_wave_z(50.0, 9.0, 2.0, elapsed_s=0.0)
        gl.upload_hud(_hud_surface())

        def snap(name: str) -> pygame.Surface:
            gl.render_frame()
            gl.render_terrain(camera)
            gl.render_water(camera, plane_z=plane, wave_z=wave, frame=0)
            gl.render_hud()
            surface = _readback_surface(gl)
            assert save_screenshot(surface, name).exists()
            return surface

        before = snap("t34_view_before.png")
        target_before = camera.target
        for _ in range(6):  # 6 帧 × ~6.7°/帧 ≈ 40° → 达 11.25 步进 3 次（yaw 33.75°）
            keys.handle_key(camera, pygame.K_LEFT, shift=True, elapsed_ms=16.7)
        keys.handle_key(camera, pygame.K_RIGHT, shift=False, elapsed_ms=16.7)  # 平移（无 SHIFT → scroll）
        assert abs(camera.yaw_deg) > 20.0  # 累进步进生效
        assert camera.target != target_before  # scroll 平移生效
        after = snap("t34_view_after_keys.png")
        diff = sum(
            1 for x in range(240, 1040, 40) for y in range(160, 720, 40) if _pixel(before, x, y) != _pixel(after, x, y)
        )
        assert diff > 30, "键位驱动后取景未变化"
        assert abs(camera.yaw_deg - 33.75) < 0.01  # 3 × 11.25（源码 32 桶步进）
