"""W5R 透视投影单测：MC2 原版针孔相机等价数学（纯函数层，零 pygame 依赖）。

演进（docs/W5R_DESIGN_20261201.md §1；M2 四轮校准按开源引擎复现）：
alariq/mc2 mclib/camera.cpp —— FOV 40°（横向）、pitch 30°、alt = 沿视线距离、
高程按 cos(pitch) 收缩。设计钉：常量单处 + scale 单调 + top 恒等 + 正逆互逆。
"""

from __future__ import annotations

import math

from pymc2.presentation.projection import (
    ALTITUDE_DEFAULT_PX,
    ALTITUDE_SCREEN_PX,
    ALTITUDE_ZOOMIN_PX,
    DEPTH_MIN_PX,
    ELEV_K,
    FOCAL_PX,
    GROUND_K,
    MECH_WORLD_HEIGHT_PX,
    PITCH_DEG,
    depth_at,
    scale_at,
    screen_to_world_iso,
    world_to_screen_iso,
)


class TestConstants:
    def test_constants_match_original_engine(self) -> None:
        """原版参数钉：FOV 40°（camera_fov）、pitch 30°（projectionAngle 默认）、
        截图档 alt = 1407wu/4 = 351.8px；focal = 640/tan(FOV/2)（横向 FOV）。"""
        assert PITCH_DEG == 30.0
        assert math.isclose(GROUND_K, 0.5, rel_tol=1e-12)
        assert math.isclose(ELEV_K, math.cos(math.radians(30.0)), rel_tol=1e-12)
        assert math.isclose(FOCAL_PX, 640.0 / math.tan(math.radians(20.0)), rel_tol=1e-12)
        assert math.isclose(ALTITUDE_SCREEN_PX, 351.8, rel_tol=1e-12)
        assert math.isclose(MECH_WORLD_HEIGHT_PX, 30.0)  # MadCat 12m = 120wu = 30px


class TestDepthScale:
    def test_center_scale_anchor(self) -> None:
        """锚点（lookAt 行）depth = alt；scale = focal/alt ≈ 5.0（官方截图档）。"""
        assert math.isclose(depth_at(360.0, 360.0), ALTITUDE_SCREEN_PX, rel_tol=1e-12)
        assert math.isclose(scale_at(360.0, 360.0), FOCAL_PX / ALTITUDE_SCREEN_PX, rel_tol=1e-12)

    def test_scale_monotonic_south_larger(self) -> None:
        """scale 随 y 递增（南近大北远小，FR-1.2 单调性依据；可视域采样）。"""
        scales = [scale_at(400.0 + y * 32.0, 640.0) for y in range(11)]
        assert all(scales[i] < scales[i + 1] for i in range(len(scales) - 1))

    def test_viewport_south_north_band(self) -> None:
        """可视域南北缘 scale ∈ 官方截图区间（≈3.3 北 / ≈6.8 南，tile 12-22% 屏宽）。"""
        s_north = scale_at(360.0 - 214.0, 360.0)
        s_south = scale_at(360.0 + 105.0, 360.0)
        assert 3.0 < s_north < 3.6
        assert 6.4 < s_south < 7.1
        assert s_south > s_north * 1.8  # 透视收敛 > 1.8:1（原版 FOV 40° 强收敛）


class TestForward:
    def test_forward_center_identity(self) -> None:
        """锚点（cam 目标 = 屏幕中心）处：世界点 == 屏幕点（z=0）。"""
        assert world_to_screen_iso(640.0, 360.0, 640.0, 360.0) == (640, 360)

    def test_forward_numeric_with_depth(self) -> None:
        """screen = ANCHOR + (world−cam)·scale（x）/·scale·sin(pitch)（y）。"""
        cam_x, cam_y = 640.0, 360.0
        y = 380.0  # 南（近）：scale > 锚点
        s = scale_at(y, cam_y)
        sx, sy = world_to_screen_iso(800.0, y, cam_x, cam_y)
        assert sx == int(640.0 + 160.0 * s)
        assert sy == int(360.0 + 20.0 * s * GROUND_K)

    def test_elevation_lifts_and_depth_scales(self) -> None:
        """高程 z 上移屏幕 y 按 cos(pitch) 收缩；近处上移量 > 远处（FR-1.3）。"""
        cam_x, cam_y = 640.0, 360.0
        _, sy_far_flat = world_to_screen_iso(640.0, 100.0, cam_x, cam_y)
        _, sy_far_elev = world_to_screen_iso(640.0, 100.0, cam_x, cam_y, z=48.0)
        _, sy_near_flat = world_to_screen_iso(640.0, 620.0, cam_x, cam_y)
        _, sy_near_elev = world_to_screen_iso(640.0, 620.0, cam_x, cam_y, z=48.0)
        lift_far = sy_far_flat - sy_far_elev
        lift_near = sy_near_flat - sy_near_elev
        assert lift_far > 0 and lift_near > 0
        assert lift_near > lift_far  # 近处同高程抬升更大（随深度缩放）
        # z 收缩 = cos(pitch)：48px 高程在 y=620 行的上移 = 48·scale(620)·cos30°（±2 取整）
        expected = 48.0 * scale_at(620.0, cam_y) * ELEV_K
        assert abs(lift_near - int(expected)) <= 2

    def test_ground_foreshortening(self) -> None:
        """地面纵向收缩 = sin(pitch)：同 32 世界 px 跨度的纵/横屏距比 ≈ 0.5。"""
        _, sy_a = world_to_screen_iso(640.0, 340.0, 640.0, 360.0)
        _, sy_b = world_to_screen_iso(640.0, 372.0, 640.0, 360.0)
        sx_a, _ = world_to_screen_iso(608.0, 360.0, 640.0, 360.0)
        sx_b, _ = world_to_screen_iso(640.0, 360.0, 640.0, 360.0)
        ratio = (sy_b - sy_a) / (sx_b - sx_a)
        assert math.isclose(ratio, GROUND_K, rel_tol=0.05)


class TestInverse:
    def test_inverse_roundtrip_flat(self) -> None:
        """逆变换 roundtrip（地图内采样，避天空区）：误差 ≤ 半 tile。"""
        for wy in (200.0, 300.0, 360.0, 420.0, 520.0):
            wx = 400.0 + (wy * 7.0) % 200.0
            sx, sy = world_to_screen_iso(wx, wy, 640.0, 360.0)
            rx, ry = screen_to_world_iso(sx, sy, 640.0, 360.0)
            assert abs(rx - wx) <= 16.0 and abs(ry - wy) <= 16.0, (wx, wy, rx, ry)

    def test_inverse_center_exact(self) -> None:
        """锚点逆变换精确回原点。"""
        rx, ry = screen_to_world_iso(640, 360, 640.0, 360.0)
        assert math.isclose(rx, 640.0, abs_tol=1e-9)
        assert math.isclose(ry, 360.0, abs_tol=1e-9)


class TestZoomAltitude:
    """W7 三档缩放（D2/D3）：alt 参数化默认恒等 + 单调性 + 三档可视域钳制。"""

    def test_u9_default_altitude_identity(self) -> None:
        """U9：不传 altitude → 输出与显式现档逐值一致（存量期望不变）。"""
        for y in (200.0, 360.0, 520.0):
            for x in (400.0, 640.0, 800.0):
                assert world_to_screen_iso(x, y, 640.0, 360.0) == world_to_screen_iso(
                    x, y, 640.0, 360.0, altitude=ALTITUDE_SCREEN_PX
                )
                assert screen_to_world_iso(x, y, 640.0, 360.0) == screen_to_world_iso(
                    x, y, 640.0, 360.0, altitude=ALTITUDE_SCREEN_PX
                )
        assert depth_at(420.0, 360.0) == depth_at(420.0, 360.0, ALTITUDE_SCREEN_PX)
        assert scale_at(420.0, 360.0) == scale_at(420.0, 360.0, ALTITUDE_SCREEN_PX)

    def test_u10_altitude_monotonic_scale(self) -> None:
        """U10：同一 (y, cam_y)——alt 减小 → scale 增大（ZoomIn 更近，FR-1.4 语义）。"""
        y, cam_y = 420.0, 360.0
        scales = [scale_at(y, cam_y, alt) for alt in (ALTITUDE_ZOOMIN_PX, ALTITUDE_DEFAULT_PX, ALTITUDE_SCREEN_PX)]
        assert scales[0] > scales[1] > scales[2]
        depths = [depth_at(y, cam_y, alt) for alt in (ALTITUDE_ZOOMIN_PX, ALTITUDE_DEFAULT_PX, ALTITUDE_SCREEN_PX)]
        assert depths[0] < depths[1] < depths[2]

    def test_u11_three_altitude_viewport_clamp(self) -> None:
        """U11：三档下北/南缘 scale 正常有效；近缘 depth 钳制生效（DEPTH_MIN_PX）。"""
        cam_y = 360.0
        for alt in (ALTITUDE_ZOOMIN_PX, ALTITUDE_DEFAULT_PX, ALTITUDE_SCREEN_PX):
            assert scale_at(cam_y - 214.0, cam_y, alt) > 0  # 北缘（远）
            assert scale_at(cam_y + 105.0, cam_y, alt) > 0  # 南缘（近）
        # ZoomIn 档南向 1000px：depth 触底钳制（原版 NearPlane 语义，防 scale 爆炸）。
        assert depth_at(cam_y + 1000.0, cam_y, ALTITUDE_ZOOMIN_PX) == DEPTH_MIN_PX
        assert scale_at(cam_y + 1000.0, cam_y, ALTITUDE_ZOOMIN_PX) == FOCAL_PX / DEPTH_MIN_PX
