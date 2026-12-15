"""T6-2 纹理超分（A3）单测：尺寸门控 + 颜色不变式 + env 开关（GL 冒烟）。

裁决（docs/TRUE3D_DESIGN_20261209.md §8 T6-2）：create_texture_from_surface
上传前 ×4 smoothscale，≤128px 源命中（官方 base/txm/overlay/水帧/贴花/sprite），
burnin/biome 整图跳过；HUD/光标不经此路径。GL 栈不可用环境 skipif。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.scene3d import (
    TERRAIN_TILE_PX,
    GLScene,
    TerrainMesh,
)

_SIZE = (320, 240)
_HAS_GL = GLScene.create(_SIZE) is not None

pytestmark = pytest.mark.skipif(not _HAS_GL, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa；CI 软渲染或本地取证）")


def _scene() -> GLScene:
    scene = GLScene.create(_SIZE)
    assert scene is not None
    return scene


def _surface(width: int, height: int, color: tuple[int, int, int] = (60, 180, 60)) -> pygame.Surface:
    pygame.init()
    pygame.display.set_mode(_SIZE)
    surface = pygame.Surface((width, height))
    surface.fill(color)
    return surface


class TestSupersampleGate:
    """T6-2 DOD：尺寸门控 + 开关行为（纹理对象尺寸结构钉）。"""

    def test_small_texture_upscaled_4x(self) -> None:
        """64px tile → 256px 纹理（官方 base/txm 域命中）。"""
        scene = _scene()
        texture = scene.create_texture_from_surface(_surface(64, 64))
        assert texture.size == (256, 256)

    def test_boundary_texture_upscaled(self) -> None:
        """128px sprite → 512px（门控上界命中）。"""
        scene = _scene()
        texture = scene.create_texture_from_surface(_surface(128, 64))
        assert texture.size == (512, 256)

    def test_large_texture_unchanged(self) -> None:
        """1536px burnin/biome 整图 → 原尺寸（整图跳过口径）。"""
        scene = _scene()
        texture = scene.create_texture_from_surface(_surface(1536, 1536))
        assert texture.size == (1536, 1536)

    def test_env_off_disables(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """env PYMC2_TEXTURE_SUPERSAMPLE=0 → 场景级关闭（对照回退口径）。"""
        monkeypatch.setenv("PYMC2_TEXTURE_SUPERSAMPLE", "0")
        scene = _scene()
        assert scene.texture_supersample is False
        texture = scene.create_texture_from_surface(_surface(64, 64))
        assert texture.size == (64, 64)

    def test_explicit_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """显式 supersample 参数覆盖场景级开关（env 关 + 显式开 → 放大生效）。"""
        monkeypatch.setenv("PYMC2_TEXTURE_SUPERSAMPLE", "0")
        scene = _scene()
        texture = scene.create_texture_from_surface(_surface(64, 64), supersample=True)
        assert texture.size == (256, 256)


class TestSupersampleRenderInvariance:
    """渲染不变式：uniform 纯色 tile 放大前后同像素（smoothscale 无色彩偏移）。"""

    def test_uniform_color_pixel_pin(self) -> None:
        """纯色 64px tile 渲染 = 平地 Lambert 锚值 86（放大不改内容）。"""
        scene = _scene()
        grass = _surface(64, 64)
        road = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
        road.fill((120, 120, 120))
        scene.upload_terrain(
            TerrainMesh.from_world_heights(__import__("numpy").zeros((41, 41), dtype="float32")), grass, road
        )
        camera = Camera3D(_SIZE)
        camera.target = (10 * TERRAIN_TILE_PX, 10 * TERRAIN_TILE_PX)
        scene.render_frame()
        scene.render_terrain(camera)
        data = scene.read_pixels()
        width, height = scene.size
        offset = ((height - 1 - (height // 2)) * width + (width // 2)) * 3
        green = data[offset + 1]
        assert 84 <= green <= 88, f"超分后纯色亮度漂移（G={green}，锚 86±2）"
