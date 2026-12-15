"""T6-1 实时动态影（A1 shadow map）单测：light_view_proj 矩阵数学 + GL 深度图冒烟。

S1 考证（2026-12-15）：moderngl 5.13 depth_texture + 无色附件 FBO 在 GL 4.1 Metal
（macOS）与 mesa llvmpipe（CI）双栈实证；深度纹理 sampler2D 采样 .r = depth 0..1。
裁决：深度图只含地形高度场（官方 blob 物影链保留——零双重变暗，§8 T6-1）；
融合 = max(官方烘焙旗标, 深度图采样) 同一 0.2 钳制域。GL 栈不可用环境 skipif
（CI 软渲染实跑 / 本地取证）。"""

from __future__ import annotations

import time

import numpy as np
import pygame
import pytest

from pymc2.infrastructure.ase_parser import AseFace, AseMeshNode
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.mech3d import MechMesh3D
from pymc2.presentation.scene3d import (
    TERRAIN_LIGHT_DIR,
    TERRAIN_TILE_PX,
    GLScene,
    TerrainMesh,
    light_view_proj,
)

_SIZE = (640, 480)
_HAS_GL = GLScene.create(_SIZE) is not None

# 高台构局：col 24..27 / row 20..23（世界 x 768..896, y 640..768）高 48px
# （from_world_heights 入参 ×WU_TO_PX=0.25 → 192 = 48px 世界高）。
_PLATEAU_CORNERS = (slice(20, 25), slice(24, 29))
_PLATEAU_TOP_Z = 48.0
# 影子落点（解析推导）：光来自东（L_xy=(-0.897,+0.261) 归一反向），高台顶
# z=48 沿光拉伸 |L_xy|/L_z≈2.68 → 影区 x ∈ [647,775], y ∈ [675,803]。
SHADOW_PT = (700.0, 730.0)
LIT_PT = (520.0, 730.0)  # 同 y 平地、光路上无遮挡
CAMERA_TARGET = (620.0, 730.0)
CAMERA_ALTITUDE = 381.0  # 视锥半宽 ~139 世界 px（两探针点均在画内）


def _plateau_mesh() -> TerrainMesh:
    heights = np.zeros((41, 41), dtype=np.float32)
    heights[_PLATEAU_CORNERS] = _PLATEAU_TOP_Z / 0.25
    return TerrainMesh.from_world_heights(heights)


def _flat_surfaces() -> tuple[pygame.Surface, pygame.Surface]:
    pygame.init()
    pygame.display.set_mode(_SIZE)
    grass = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    grass.fill((60, 180, 60))
    road = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    road.fill((120, 120, 120))
    return grass, road


def _shadow_camera(yaw_deg: float = 0.0) -> Camera3D:
    camera = Camera3D(_SIZE, altitude=CAMERA_ALTITUDE)
    camera.target = CAMERA_TARGET
    camera.yaw_deg = yaw_deg
    return camera


class TestLightViewProj:
    """light_view_proj 矩阵数学（无 GL——CI 全量跑）。"""

    _VP = light_view_proj((0.0, 0.0), (1280.0, 1280.0), 48.0, TERRAIN_LIGHT_DIR)

    def test_center_maps_to_ndc_origin(self) -> None:
        """地形中心（z=最高/2）→ NDC 原点（正交盒居中 + near=0/far=3000 锚）。"""
        p = self._VP @ np.array([640.0, 640.0, 24.0, 1.0], dtype=np.float32)
        ndc = p[:3] / p[3]
        assert abs(ndc[0]) < 1e-3 and abs(ndc[1]) < 1e-3 and abs(ndc[2]) < 1e-3

    def test_depth_increases_away_from_light(self) -> None:
        """深度沿 −L 递增（遮挡物浅、阴影接收面深——shader 判据方向锚）。"""
        light = np.asarray(TERRAIN_LIGHT_DIR, dtype=np.float64)
        light = light / np.linalg.norm(light)
        base = np.array([640.0, 640.0, 24.0])

        def depth_at(point: np.ndarray) -> float:
            p = self._VP @ np.array([*point, 1.0], dtype=np.float32)
            ndc = p[:3] / p[3]
            return float(ndc[2] * 0.5 + 0.5)

        toward = depth_at(base + light * 50.0)  # 靠近光源 → 更浅
        away = depth_at(base - light * 50.0)  # 远离光源 → 更深
        assert away - toward > 0.02  # ±50 沿 L = z_view ±50 → Δdepth 0.033

    def test_terrain_corners_inside_frustum(self) -> None:
        """地形 8 角（含最高点）全部落在深度图 NDC 域内（正交盒覆盖锚）。"""
        for x in (0.0, 1280.0):
            for y in (0.0, 1280.0):
                for z in (0.0, 48.0):
                    p = self._VP @ np.array([x, y, z, 1.0], dtype=np.float32)
                    ndc = p[:3] / p[3]
                    assert -1.0 <= ndc[0] <= 1.0 and -1.0 <= ndc[1] <= 1.0 and -1.0 <= ndc[2] <= 1.0

    def test_shadow_stretch_margin(self) -> None:
        """高台顶影子落点在正交盒内（拉伸比 2.68 余量锚——max_z×3+64 覆盖）。"""
        # 高台顶西南角 (768, 640, 48) 的影子落点 = 该点沿 −L_xy 投影回 z=0 平面
        light = np.asarray(TERRAIN_LIGHT_DIR, dtype=np.float64)
        light = light / np.linalg.norm(light)
        top = np.array([768.0, 640.0, 48.0])
        t = top[2] / light[2]
        ground_hit = top[:2] - light[:2] * t  # 影子地面落点
        p = self._VP @ np.array([*ground_hit, 0.0, 1.0], dtype=np.float32)
        ndc = p[:3] / p[3]
        assert -1.0 <= ndc[0] <= 1.0 and -1.0 <= ndc[1] <= 1.0


@pytest.mark.skipif(not _HAS_GL, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa；CI 软渲染或本地取证）")
class TestShadowMapPipeline:
    """T6-1 DOD：深度 pass + 地形自阴影 + 机甲受影（GL 冒烟像素钉）。"""

    def test_plateau_casts_realtime_shadow(self) -> None:
        """高台西侧地面变暗（shadow clamp 0.2 域）+ 东侧受光不变（Lambert 域）。

        数学锚（草绿 60）：受光平地 = 60×(0.1216+0.3575) ≈ 86；影内
        = 60×(0.1216+0.2) ≈ 58。无深度图帧（off）两点恒等 86（旧口径回归钉）。"""

        def green_at(camera: Camera3D, wx: float, wy: float, *, with_shadow: bool) -> float:
            scene = self._scene
            assert scene is not None
            scene.render_frame()
            if with_shadow:
                scene.render_shadow_map()
            scene.render_terrain(camera)
            data = scene.read_pixels()
            sx, sy = camera.world_to_screen((wx, wy, 0.0))
            sx, sy = int(sx), int(sy)
            width, height = scene.size
            values = [
                data[((height - 1 - (sy + dy)) * width + (sx + dx)) * 3 + 1]
                for dx in (-2, -1, 0, 1, 2)
                for dy in (-2, -1, 0, 1, 2)
                if 0 <= sx + dx < width and 0 <= sy + dy < height
            ]
            assert values, f"探针 ({sx},{sy}) 出屏"
            return sum(values) / len(values)

        pygame.init()
        pygame.display.set_mode(_SIZE)
        self._scene = GLScene.create(_SIZE)
        assert self._scene is not None
        grass, road = _flat_surfaces()
        self._scene.upload_terrain(_plateau_mesh(), grass, road)
        camera = _shadow_camera()
        try:
            self._scene.render_frame()
            self._scene.render_shadow_map()
            # 深度图内容诊断钉：地形深度已写入（非全 0/全 1——llvmpipe 采样
            # 诊断锚：min < 0.5 < max = 高台浅/地面深双域分布）
            shadow = self._scene._shadow
            assert shadow is not None and shadow.light_vp is not None
            depth = np.frombuffer(shadow.texture.read(), dtype=shadow.texture.dtype).reshape(1024, 1024)
            # 双域钉：地形深度已写入（min < 0.5 = 高台浅域）且清屏生效（背景 1.0）
            assert float(depth.min()) < 0.5 < float(depth.max()), (
                f"深度图内容异常（min={depth.min():.4f} max={depth.max():.4f}）"
            )
            lit = green_at(camera, *LIT_PT, with_shadow=True)
            shadowed = green_at(camera, *SHADOW_PT, with_shadow=True)
            lit_off = green_at(camera, *LIT_PT, with_shadow=False)
            shadowed_off = green_at(camera, *SHADOW_PT, with_shadow=False)
            assert lit - shadowed >= 15.0, f"实时影未生效（Δ={lit - shadowed:.1f}）"
            assert abs(lit - lit_off) <= 2.0  # 受光区不受深度图影响
            assert abs(shadowed_off - lit_off) <= 2.0  # off 路径 = 旧口径恒等
        finally:
            self._release()

    def test_mech_receives_terrain_shadow(self) -> None:
        """机甲盒立于影区：东面受光（lambert 0.897 → 红 204）被钳到 0.2 → 红 64。

        光来自东（L=+x 主向）→ 受光面 = 东面（+x 法线）；yaw −90 = 相机在东侧
        向西看（东面 face-on）；无深度图时同机位红 204（因子 1.019 不触 255）。
        影区盒（高台西侧 x 768 以西）东面光线即撞高台壁 → 钳 0.2 → 64。"""

        def box_red(wx: float, wy: float, *, with_shadow: bool) -> int:
            scene = self._scene
            assert scene is not None
            camera = _shadow_camera(yaw_deg=-90.0)
            scene.upload_mech(_box_mesh(), _box_texture())
            scene.render_frame()
            if with_shadow:
                scene.render_shadow_map()
            scene.render_terrain(camera)
            scene.render_mech(camera, (wx, wy), heading_deg=0.0, z=0.5)
            data = scene.read_pixels()
            sx, sy = camera.world_to_screen((wx, wy, 4.5))
            sx, sy = int(sx), int(sy)
            width, height = scene.size
            best = 0
            for dx in range(-45, 46, 2):
                for dy in range(-45, 46, 2):
                    x, y = sx + dx, sy + dy
                    if 0 <= x < width and 0 <= y < height:
                        offset = ((height - 1 - y) * width + x) * 3
                        red, green, blue = data[offset], data[offset + 1], data[offset + 2]
                        if red > green + 30 and red > blue + 30:
                            best = max(best, int(red))
            return best

        pygame.init()
        pygame.display.set_mode(_SIZE)
        self._scene = GLScene.create(_SIZE)
        assert self._scene is not None
        grass, road = _flat_surfaces()
        self._scene.upload_terrain(_plateau_mesh(), grass, road)
        try:
            lit = box_red(*LIT_PT, with_shadow=True)
            shadowed = box_red(*SHADOW_PT, with_shadow=True)
            assert lit >= 150, f"受光机甲面未命中（红={lit}）"
            assert lit - shadowed >= 40.0, f"机甲受影未生效（红 {lit}→{shadowed}）"
        finally:
            self._release()

    def test_terrain_sampling_switch_pak_session(self) -> None:
        """分域开关：terrain_shadow_sampling=False（官方 pak 会话口径）→ 地形
        fragment 关采样，深度 pass 已跑也不影响观感（T5-11 官方观感保护钉）。"""

        def green_at(scene: GLScene, wx: float, wy: float) -> float:
            scene.render_frame()
            scene.render_shadow_map()
            scene.render_terrain(camera)
            data = scene.read_pixels()
            sx, sy = camera.world_to_screen((wx, wy, 0.0))
            sx, sy = int(sx), int(sy)
            width, height = scene.size
            values = [
                data[((height - 1 - (sy + dy)) * width + (sx + dx)) * 3 + 1]
                for dx in (-2, -1, 0, 1, 2)
                for dy in (-2, -1, 0, 1, 2)
                if 0 <= sx + dx < width and 0 <= sy + dy < height
            ]
            assert values
            return sum(values) / len(values)

        pygame.init()
        pygame.display.set_mode(_SIZE)
        self._scene = GLScene.create(_SIZE)
        assert self._scene is not None
        grass, road = _flat_surfaces()
        self._scene.upload_terrain(_plateau_mesh(), grass, road, terrain_shadow_sampling=False)
        assert self._scene._terrain_shadow_sampling is False
        camera = _shadow_camera()
        try:
            lit = green_at(self._scene, *LIT_PT)
            shadowed = green_at(self._scene, *SHADOW_PT)
            assert abs(lit - shadowed) <= 2.0, f"pak 会话地形仍被实时影压暗（{lit} vs {shadowed}）"
        finally:
            self._release()

    def test_shadow_frame_budget(self) -> None:
        """30 帧（深度 pass + 地形）≤ 2.0s（软渲染 CI 口径——深度图 1024² 全网格）。"""
        pygame.init()
        pygame.display.set_mode(_SIZE)
        self._scene = GLScene.create(_SIZE)
        assert self._scene is not None
        grass, road = _flat_surfaces()
        self._scene.upload_terrain(_plateau_mesh(), grass, road)
        camera = _shadow_camera()
        try:
            start = time.perf_counter()
            for _ in range(30):
                self._scene.render_frame()
                self._scene.render_shadow_map()
                self._scene.render_terrain(camera)
            elapsed = time.perf_counter() - start
            assert elapsed <= 2.0
        finally:
            self._release()

    _scene: GLScene | None = None

    def _release(self) -> None:
        if self._scene is not None:
            self._scene.ctx.release()
            self._scene = None


def _box_mesh() -> MechMesh3D:
    """合成机甲盒（16px 立方，绕序一致外向法线——top +z / west −x 等）。"""
    s = 8.0
    v = [(-s, -s, 0.0), (s, -s, 0.0), (s, s, 0.0), (-s, s, 0.0), (-s, -s, s), (s, -s, s), (s, s, s), (-s, s, s)]
    faces = [  # 外向 CCW：top/bottom/south/north/east/west
        AseFace(4, 5, 6, 0),
        AseFace(4, 6, 7, 0),
        AseFace(0, 3, 2, 0),
        AseFace(0, 2, 1, 0),
        AseFace(0, 1, 5, 0),
        AseFace(0, 5, 4, 0),
        AseFace(3, 7, 6, 0),
        AseFace(3, 6, 2, 0),
        AseFace(1, 2, 6, 0),
        AseFace(1, 6, 5, 0),
        AseFace(0, 4, 7, 0),
        AseFace(0, 7, 3, 0),
    ]
    node = AseMeshNode(
        name="mc_box",
        vertices=tuple(v),
        faces=tuple(faces),
        uvs=tuple((0.0, 0.0) for _ in range(8)),
        face_uvs=tuple((0, 0, 0) for _ in faces),
    )
    return MechMesh3D.from_nodes((node,), scale=1.0)


def _box_texture() -> pygame.Surface:
    pygame.init()
    pygame.display.set_mode(_SIZE)
    texture = pygame.Surface((8, 8))
    texture.fill((200, 40, 40))
    return texture
