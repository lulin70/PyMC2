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
from pymc2.infrastructure.ase_parser import AseFace, AseMeshNode
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.mech3d import MechMesh3D
from pymc2.presentation.scene3d import (
    CLEAR_COLOR,
    TERRAIN_AMBIENT,
    TERRAIN_DIFFUSE,
    TERRAIN_LIGHT_DIR,
    TERRAIN_TILE_PX,
    GLScene,
    TerrainMesh,
)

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
        norm = math.sqrt(sum(c * c for c in TERRAIN_LIGHT_DIR))
        factor = TERRAIN_AMBIENT + TERRAIN_DIFFUSE * (TERRAIN_LIGHT_DIR[2] / norm)  # n=(0,0,1)：dot = L.z/|L|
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


def _mech_box_mesh() -> MechMesh3D:
    """合成机甲盒网格（16px 立方；面展开由 MechMesh3D 完成）。"""
    s = 8.0
    v = [(-s, -s, 0.0), (s, -s, 0.0), (s, s, 0.0), (-s, s, 0.0), (-s, -s, s), (s, -s, s), (s, s, s), (-s, s, s)]
    faces = [
        AseFace(0, 1, 2, 0),
        AseFace(0, 2, 3, 0),
        AseFace(4, 6, 5, 0),
        AseFace(4, 7, 6, 0),
        AseFace(0, 5, 1, 0),
        AseFace(0, 4, 5, 0),
        AseFace(1, 6, 2, 0),
        AseFace(1, 5, 6, 0),
        AseFace(2, 7, 3, 0),
        AseFace(2, 6, 7, 0),
        AseFace(3, 4, 0, 0),
        AseFace(3, 7, 4, 0),
    ]
    node = AseMeshNode(
        name="mc_box",
        vertices=tuple(v),
        faces=tuple(faces),
        uvs=tuple((0.0, 0.0) for _ in range(8)),
        face_uvs=tuple((0, 0, 0) for _ in faces),
    )
    return MechMesh3D.from_nodes((node,), scale=1.0)


def _mech_texture() -> pygame.Surface:
    pygame.init()
    pygame.display.set_mode(_SIZE)
    texture = pygame.Surface((8, 8))
    texture.fill((200, 40, 40))
    return texture


class TestMechRenderPipeline:
    """T3-2 DOD：机甲上传 + model matrix 任意角渲染 + readback 像素钉（GL 冒烟）。"""

    def test_mech_upload_render_center_pixel(self) -> None:
        """机甲置于屏幕中心：readback 命中机甲贴图色（红盒），非清屏底色。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        texture = pygame.Surface((8, 8))
        texture.fill((200, 40, 40))
        scene.upload_mech(_mech_box_mesh(), texture)
        camera = Camera3D(_SIZE)
        camera.target = (320.0, 320.0)
        scene.render_frame()
        scene.render_mech(camera, (320.0, 320.0), heading_deg=0.0)
        data = scene.read_pixels()
        px = _pixel_at(data, _SIZE, _SIZE[0] // 2, _SIZE[1] // 2)
        red, green, blue = px
        # 机甲贴图红色基调命中（T5-8 官方标定：屏心命中背光侧面 → 纯 ambient
        # 0.1216×(200,40,40)=(24,5,5)——色相比不变，裕度 +15）
        assert red > green + 15 and red > blue + 15

    def test_mech_heading_rotation_changes_silhouette(self) -> None:
        """朝向旋转：heading 0 vs 180 的地面足迹不同（任意角 model matrix 生效钉）。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        texture = pygame.Surface((8, 8))
        texture.fill((200, 40, 40))
        mesh = MechMesh3D.from_nodes(
            (
                AseMeshNode(
                    name="mc_bar",
                    vertices=((-6.0, -32.0, 0.0), (6.0, -32.0, 0.0), (6.0, 32.0, 0.0), (-6.0, 32.0, 8.0)),
                    faces=(AseFace(0, 1, 2, 0), AseFace(0, 2, 3, 0)),
                    uvs=tuple((0.0, 0.0) for _ in range(4)),
                    face_uvs=((0, 1, 2), (0, 2, 3)),
                ),
            ),
            scale=1.0,
        )
        scene.upload_mech(mesh, texture)
        camera = Camera3D(_SIZE)
        camera.target = (320.0, 320.0)

        def red_count(heading: float) -> int:
            scene.render_frame()
            scene.render_mech(camera, (320.0, 320.0), heading_deg=heading)
            data = scene.read_pixels()
            # T5-8 官方标定：受光面 red ≈ 200×0.479 ≈ 96（阈值 40；背光面 24 排除）
            return sum(1 for i in range(0, len(data), 3) if data[i] > 40 and data[i + 1] < 40)

        north_south = red_count(0.0)  # 长条南北向 → 高屏占比
        east_west = red_count(90.0)  # 旋转 90 → 东西向（远小近大被透视压缩）
        assert north_south != east_west

    def test_mech_frame_budget(self) -> None:
        """100 帧机甲渲染 ≤ 1.0s（软渲染 CI 口径；单机甲 draw）。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        texture = pygame.Surface((8, 8))
        texture.fill((200, 40, 40))
        scene.upload_mech(_mech_box_mesh(), texture)
        camera = Camera3D(_SIZE)
        camera.target = (320.0, 320.0)
        start = time.perf_counter()
        for _ in range(100):
            scene.render_frame()
            scene.render_mech(camera, (320.0, 320.0), heading_deg=45.0)
        elapsed = time.perf_counter() - start
        assert elapsed <= 1.0


class TestEffectsPipeline:
    """T3-3 DOD：水面 pass + 地面贴花 + 粒子 billboard 渲染像素钉（GL 冒烟）。"""

    def test_water_render_center_pixel(self) -> None:
        """水面 pass：水域 tile 中央像素 = 水纹理基调 + alpha 混合（蓝色主导）。

        深度语义（T3-5 终审轮）：水面平面须高于水床地形（z-fight 规避 plane_z=2）。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        water_tex = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
        water_tex.fill((40, 60, 180))
        grass, road = _flat_surfaces()
        mesh = TerrainMesh.from_elevation(_hill_grid(), water_tiles=frozenset({(16, 20)}))
        scene.upload_terrain(mesh, grass, road, water_surfaces=(water_tex,))
        camera = Camera3D(_SIZE)
        camera.target = (16 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        scene.render_frame()
        scene.render_terrain(camera)
        scene.render_water(camera, plane_z=2.0, wave_z=0.0)
        data = scene.read_pixels()
        # 水面 quad 屏幕覆盖区以探针实证为准（平地 tile、plane_z=2 → 屏心偏上）
        best = max(
            ((_pixel_at(data, _SIZE, x, y) for x in range(300, 340, 5) for y in range(190, 250, 5))),
            key=lambda p: p[2],
        )
        red, green, blue = best
        assert blue > red and blue > green  # 水纹贴图蓝色基调（alpha 混合仍主导色相）

    def test_water_no_tiles_no_batch(self) -> None:
        """无水域 tile / 无水纹帧 → 水面批 None（render_water 零操作，无崩溃）。"""
        scene = _scene()
        grass, road = _flat_surfaces()
        scene.upload_terrain(TerrainMesh.from_elevation(_hill_grid()), grass, road, water_surfaces=())
        assert scene._water is None
        camera = Camera3D(_SIZE)
        scene.render_frame()
        scene.render_water(camera, plane_z=0.0, wave_z=0.0)  # 不抛错即可

    def test_decal_renders_with_texture_alpha(self) -> None:
        """地面贴花：半透明黑 overlay 叠于草地 → 中心像素变暗（贴地弯折 + alpha 生效钉）。

        深度语义（T3-5 终审轮）：平地 tile 贴花（+0.5 抬升过深度）——尖峰坡面
        曲率会割裂贴花 quad（线性弯折 < 网格曲率），故避开 spike。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        grass, road = _flat_surfaces()
        mesh = TerrainMesh.from_elevation(_hill_grid())
        scene.upload_terrain(mesh, grass, road)
        decal = pygame.Surface((16, 16), pygame.SRCALPHA)
        decal.fill((0, 0, 0, 180))  # 深色烧灼 overlay（Scorch*.tga 形态）
        center = (16 * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2, 20 * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2)
        scene.upload_decal(decal, center, size_px=16.0)
        camera = Camera3D(_SIZE)
        camera.target = (center[0], center[1])
        scene.render_frame()
        scene.render_terrain(camera)
        scene.render_decals(camera)
        data = scene.read_pixels()
        # 贴花中心 ≈ 屏心（平地 +0.5 抬升过深度）；取样屏心偏东
        px = _pixel_at(data, _SIZE, _SIZE[0] // 2 + 4, _SIZE[1] // 2)
        red, green, _blue = px
        assert green < 100  # 深色贴花压暗草地（提亮后草地 ~255 钳制）

    def test_billboard_render_center_pixel(self) -> None:
        """粒子 billboard：纯色面片命中屏心（MC2_ISEFFECTS alpha 面片口径）。

        深度语义（T3-5 终审轮）：billboard 于平地上空（尖峰 tile 会整面遮挡）。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        grass, road = _flat_surfaces()
        mesh = TerrainMesh.from_elevation(_hill_grid())
        scene.upload_terrain(mesh, grass, road)
        camera = Camera3D(_SIZE)
        camera.target = (16 * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2, 20 * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2)
        scene.render_frame()
        scene.render_terrain(camera)
        scene.render_billboard(
            camera,
            (16 * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2, 20 * TERRAIN_TILE_PX + TERRAIN_TILE_PX / 2, 8.0),
            size_px=24.0,
            color=(1.0, 0.9, 0.2, 1.0),
        )
        data = scene.read_pixels()
        # billboard 中心 ≈ 屏心（z=8 高于平地 → 深度测试通过）
        best = max(
            ((_pixel_at(data, _SIZE, x, y) for x in range(305, 335, 5) for y in range(225, 255, 5))),
            key=lambda p: p[0],
        )
        red, green, blue = best
        assert red > 200 and green > 180 and blue < 100  # 黄色 tracer 命中


class TestHudCursorPipeline:
    """T3-4 DOD：HUD 正交叠加 + 光标 sprite 渲染像素钉（GL 冒烟——设计 §3 纹理叠加）。"""

    def test_hud_overlay_bottom_bar(self) -> None:
        """HUD 全幅 quad：底部半透明面板压过地形（屏幕空间 2D 叠加语义钉）。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        grass, road = _flat_surfaces()
        scene.upload_terrain(TerrainMesh.from_elevation(_hill_grid()), grass, road)
        hud = pygame.Surface(_SIZE, pygame.SRCALPHA)
        hud.fill((0, 0, 0, 0))  # 全透明主体（场景透出）
        bar = pygame.Rect(0, _SIZE[1] - 80, _SIZE[0], 80)
        hud.fill((40, 40, 48, 220), bar)  # 底部 HUD 面板（近实心）
        scene.upload_hud(hud)
        camera = Camera3D(_SIZE)
        camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        scene.render_frame()
        scene.render_terrain(camera)
        scene.render_hud()
        data = scene.read_pixels()
        px_top = _pixel_at(data, _SIZE, _SIZE[0] // 2, 100)  # 透明区 → 草地透出
        px_bar = _pixel_at(data, _SIZE, _SIZE[0] // 2, _SIZE[1] - 40)  # 面板区 → HUD 色
        red, green, blue = px_top
        assert green > red and green > blue  # 透明区场景主导
        # 面板色 = alpha 220 混合（HUD 0.863 × (40,40,48) + 0.137 × 提亮草地）
        norm = math.sqrt(sum(c * c for c in TERRAIN_LIGHT_DIR))
        factor = TERRAIN_AMBIENT + TERRAIN_DIFFUSE * (TERRAIN_LIGHT_DIR[2] / norm)  # 平地 Lambert 系数
        terr = tuple(min(255.0, c * factor) for c in (60, 180, 60))
        alpha = 220 / 255
        expected = tuple(round(alpha * h + (1 - alpha) * t) for h, t in zip((40, 40, 48), terr, strict=True))
        assert all(abs(v - e) <= 3 for v, e in zip(px_bar, expected, strict=True))  # 混合命中（常量同源推导）

    def test_cursor_sprite_rendered_at_position(self) -> None:
        """光标 sprite：热点对齐 NDC 重绘（32px sprite 于 (100,100) 命中）。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        cursor = pygame.Surface((32, 32), pygame.SRCALPHA)
        cursor.fill((255, 200, 0, 255))  # 黄色 sprite（贴图色替身）
        scene.upload_cursor(cursor, size=(32.0, 32.0), hotspot=(16.0, 16.0))
        scene.render_frame()
        scene.render_cursor(100.0, 100.0)
        data = scene.read_pixels()
        px = _pixel_at(data, _SIZE, 100, 100)  # 光标中心 = 热点（16,16）→ 屏 (100,100)
        red, green, blue = px
        assert red > 200 and green > 150 and blue < 120  # 黄色 sprite 命中

    def test_cursor_follows_position(self) -> None:
        """光标逐帧重写 NDC quad（两位置 sprite 不同屏——机制钉）。"""
        scene = _scene()
        pygame.init()
        pygame.display.set_mode(_SIZE)
        cursor = pygame.Surface((32, 32), pygame.SRCALPHA)
        cursor.fill((255, 60, 60, 255))
        scene.upload_cursor(cursor, size=(32.0, 32.0), hotspot=(16.0, 16.0))

        def red_at(x: int, y: int) -> bool:
            scene.render_frame()
            scene.render_cursor(float(x), float(y))
            r, g, b = _pixel_at(scene.read_pixels(), _SIZE, x, y)
            return r > 180 and g < 120

        assert red_at(200, 200) and red_at(420, 360)  # 两位置均命中（Buffer 重写生效）
