"""W5R 透视投影单测：针孔相机数学（纯函数层，零 pygame 依赖）。

演进（docs/W5R_DESIGN_20261201.md §1）：W3 仿射（y×cos30°）被 M2 用户验收否决
（观感仍俯视）→ W5R 固定俯角透视（近大远小 + 高程随深度缩放）。
设计钉：常量单处 + scale 单调 + top 恒等（top 公式不进本模块）。
"""

from __future__ import annotations

import math

from pymc2.presentation.projection import (
    CAM_HEIGHT_PX,
    FOCAL_PX,
    GROUND_K,
    PITCH_DEG,
    depth_at,
    scale_at,
    world_to_screen_iso,
)


class TestConstants:
    def test_constants_single_source(self) -> None:
        """W5R 相机常量单处钉（三轮校准：俯角 35°（官方地面椭圆比 0.58）/ 焦距 1.6×）。"""
        assert PITCH_DEG == 35.0
        assert math.isclose(GROUND_K, math.sin(math.radians(35.0)), rel_tol=1e-12)
        assert math.isclose(FOCAL_PX, 1.6 * CAM_HEIGHT_PX, rel_tol=1e-12)

    def test_center_scale_covers_screen(self) -> None:
        """锚点行 scale = 1.6（世界:屏幕 1:1.6）；可视域南北缘 s 均 >1（无露底）。"""
        assert math.isclose(scale_at(360.0, 360.0), 1.6, rel_tol=1e-12)
        assert scale_at(0.0, 360.0) > 1.05  # 北缘（最远可视行）仍超覆屏宽
        assert scale_at(720.0, 360.0) > 1.05  # 南缘（最近可视行）


class TestDepthScale:
    def test_scale_monotonic_south_larger(self) -> None:
        """scale 随 y 递增（南近大北远小，FR-1.2 近大远小依据）。"""
        scales = [scale_at(y * 32.0, 640.0) for y in range(40)]
        assert all(scales[i] < scales[i + 1] for i in range(len(scales) - 1))

    def test_depth_far_north_larger(self) -> None:
        """北（远）depth 更大；下限钳制生效（不随距离无界发散）。"""
        assert depth_at(0.0, 640.0) > depth_at(640.0, 640.0)
        assert depth_at(-100000.0, 640.0) == max(
            300.0, CAM_HEIGHT_PX + (640.0 + 100000.0) * math.sin(math.radians(PITCH_DEG))
        )


class TestForward:
    def test_forward_center_identity(self) -> None:
        """锚点（cam 目标 = 屏幕中心）处：世界点 == 屏幕点（z=0）。"""
        assert world_to_screen_iso(640.0, 360.0, 640.0, 360.0) == (640, 360)

    def test_forward_numeric_with_depth(self) -> None:
        """screen = ANCHOR + (world−cam)·scale；数值断言（截断取整）。"""
        cam_x, cam_y = 640.0, 360.0
        y = 680.0  # 南（近）：scale > 1
        s = scale_at(y, cam_y)
        sx, sy = world_to_screen_iso(800.0, y, cam_x, cam_y)
        assert sx == int(640.0 + 160.0 * s)
        assert sy == int(360.0 + 320.0 * s * GROUND_K)

    def test_elevation_lifts_and_depth_scales(self) -> None:
        """高程 z 上移屏幕 y；近处上移量 > 远处（FR-1.3）。"""
        cam_x, cam_y = 640.0, 360.0
        _, sy_far_flat = world_to_screen_iso(640.0, 100.0, cam_x, cam_y)
        _, sy_far_elev = world_to_screen_iso(640.0, 100.0, cam_x, cam_y, z=48.0)
        _, sy_near_flat = world_to_screen_iso(640.0, 620.0, cam_x, cam_y)
        _, sy_near_elev = world_to_screen_iso(640.0, 620.0, cam_x, cam_y, z=48.0)
        lift_far = sy_far_flat - sy_far_elev
        lift_near = sy_near_flat - sy_near_elev
        assert lift_far > 0 and lift_near > 0
        assert lift_near > lift_far  # 近处同高程抬升更大（随深度缩放）

    def test_ground_foreshortening(self) -> None:
        """地面纵向跨度收缩：GROUND_K = sin(35°) < 1（斜视角依据，非俯视 1:1）。"""
        _, sy_top = world_to_screen_iso(640.0, 0.0, 640.0, 360.0)
        _, sy_bottom = world_to_screen_iso(640.0, 720.0, 640.0, 360.0)
        span = sy_bottom - sy_top
        assert span < 720  # 同世界跨度的屏幕投影 < 原跨度（收缩）
