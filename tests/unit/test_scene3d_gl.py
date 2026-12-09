"""T3-0/T3-1 GL 单测（docs/TRUE3D_DESIGN_20261209.md §5/T3-0、T3-1）：上下文获取/
清屏/readback/帧预算；地形上传 + Lambert 渲染像素钉。GL 栈不可用环境 skipif
（设计 §7：CI mesa 软渲染或本地取证）。"""

from __future__ import annotations

import math
import time

import moderngl
import pygame
import pytest

from pymc2.domain.elevation import ElevationGrid
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.scene3d import CLEAR_COLOR, TERRAIN_TILE_PX, GLScene, TerrainMesh

_SIZE = (640, 480)
_HAS_GL = GLScene.create(_SIZE) is not None

pytestmark = pytest.mark.skipif(not _HAS_GL, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa；CI 软渲染或本地取证）")


def _scene() -> GLScene:
    scene = GLScene.create(_SIZE)
    assert scene is not None
    return scene


def _hill_grid() -> ElevationGrid:
    """单丘构局（T3-1 网格单测同构）：中心 (20,20) 高 3。"""
    rows = [[0] * 40 for _ in range(40)]
    rows[20][20] = 3
    return ElevationGrid(rows)


def _flat_surfaces() -> tuple[pygame.Surface, pygame.Surface]:
    """草地/道路纹理面（32×32 纯色；convert_alpha 需 dummy 视频面先就绪）。"""
    pygame.init()
    pygame.display.set_mode(_SIZE)
    grass = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    grass.fill((60, 180, 60))
    road = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    road.fill((120, 120, 120))
    return grass, road


def _pixel_at(data: bytes, size: tuple[int, int], x: int, y: int) -> tuple[int, int, int]:
    """readback 像素采样（GL 帧缓冲原点左下，行序自底向上 → 行翻转）。"""
    width, height = size
    row = height - 1 - y
    offset = (row * width + x) * 3
    return data[offset], data[offset + 1], data[offset + 2]


_CLEAR_RGB = tuple(int(round(c * 255)) for c in CLEAR_COLOR[:3])


class TestGLSceneSkeleton:
    """T3-0 DOD：上下文创建/清屏 60fps 预算/readback。"""

    def test_context_created_and_cleared(self) -> None:
        scene = _scene()
        assert isinstance(scene.ctx, moderngl.Context)
        assert scene.ctx.viewport == (0, 0, *_SIZE)
        scene.render_frame()
        # readback：清屏色命中（framebuffer 像素钉，T3-1 起沿用此断言风格）
        data = scene.read_pixels()
        assert len(data) == _SIZE[0] * _SIZE[1] * 3
        assert data[0:3] == bytes(int(round(c * 255)) for c in CLEAR_COLOR[:3])

    def test_frame_budget_60fps(self) -> None:
        """100 帧清屏 ≤ 2.0s（20ms/帧预算内——60fps 16ms + 余量；软渲染 CI 口径）。"""
        scene = _scene()
        start = time.perf_counter()
        for _ in range(100):
            scene.render_frame()
        elapsed = time.perf_counter() - start
        assert elapsed <= 2.0

    def test_resize_updates_viewport(self) -> None:
        scene = _scene()
        scene.resize((320, 240))
        assert scene.ctx.viewport == (0, 0, 320, 240)
        assert scene.size == (320, 240)


class TestTerrainRenderPipeline:
    """T3-1 DOD：地形上传 + Lambert 渲染 + readback 像素钉（GL 冒烟）。"""

    def test_terrain_upload_and_render_center_pixel(self) -> None:
        """相机对准地形中心：readback 中心像素 = 草地基调（纹理命中 + 非清屏底色）。"""
        scene = _scene()
        grass, road = _flat_surfaces()
        scene.upload_terrain(TerrainMesh.from_elevation(_hill_grid()), grass, road)
        camera = Camera3D(_SIZE)
        camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        scene.render_frame()
        scene.render_terrain(camera)
        data = scene.read_pixels()
        px = _pixel_at(data, _SIZE, _SIZE[0] // 2, _SIZE[1] // 2)
        assert px != _CLEAR_RGB  # 地形接管中心（非清屏底色）
        red, green, blue = px
        assert green > red and green > blue  # 草地基调（纹理 UV 命中钉）

    def test_terrain_lambert_slope_shading(self) -> None:
        """坡面明暗：平地像素亮度 = ambient + diffuse·dot(n, L)（Lambert 公式像素钉）。"""
        scene = _scene()
        grass, road = _flat_surfaces()
        scene.upload_terrain(TerrainMesh.from_elevation(_hill_grid()), grass, road)
        camera = Camera3D(_SIZE)
        camera.target = (10 * TERRAIN_TILE_PX, 10 * TERRAIN_TILE_PX)  # 远端平地（法线 +z）
        scene.render_frame()
        scene.render_terrain(camera)
        data = scene.read_pixels()
        red, green, _blue = _pixel_at(data, _SIZE, _SIZE[0] // 2, _SIZE[1] // 2)
        norm = math.sqrt(0.35**2 + 0.5**2 + 0.78**2)
        factor = 0.55 + 0.45 * (0.78 / norm)  # n=(0,0,1)：dot = L.z/|L|
        expected = round(60 * factor)
        assert abs(red - expected) <= 2  # Lambert 调制精确命中（±2 容差）

    def test_terrain_frame_budget(self) -> None:
        """30 帧地形渲染 ≤ 2.0s（软渲染 CI 口径；640×480 全网格 draw）。"""
        scene = _scene()
        grass, road = _flat_surfaces()
        scene.upload_terrain(TerrainMesh.from_elevation(_hill_grid()), grass, road)
        camera = Camera3D(_SIZE)
        camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        start = time.perf_counter()
        for _ in range(30):
            scene.render_frame()
            scene.render_terrain(camera)
        elapsed = time.perf_counter() - start
        assert elapsed <= 2.0
