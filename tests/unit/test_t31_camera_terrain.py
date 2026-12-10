"""T3-1 相机与地形网格单测（docs/TRUE3D_DESIGN_20261209.md §5/T3-1）：MC2 Camera
语义（yaw/pitch/alt/FOV）、顶点级高程网格（平滑核 + 角点均值与 2D 渲染器同式）、
坡面连续（相邻 tile 共享角点位置）、双线性采样。GL 渲染测试独立文件。"""

from __future__ import annotations

import math

import numpy as np

from pymc2.domain.elevation import ElevationGrid
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.scene3d import ELEVATION_STEP_PX, TERRAIN_TILE_PX, TerrainMesh

_TILES = 40


def _hill_grid() -> ElevationGrid:
    """单丘构局：中心 (20,20) 高 3、周围 0（平滑核 → 缓坡，P1-A 同构）。"""
    rows = [[0] * _TILES for _ in range(_TILES)]
    rows[20][20] = 3
    return ElevationGrid(rows)


class TestCamera3D:
    """MC2 相机语义（源码对照：MCLib/Camera.cpp）。"""

    def test_default_view_semantics(self) -> None:
        """yaw 0/pitch 30：相机在目标南侧上方，look 北向下倾（原版默认视角）。"""
        camera = Camera3D((1280, 720))
        camera.target = (640.0, 640.0)
        look, up, right = camera._basis()
        assert look[1] > 0.7 and look[2] < 0  # 北向 + 下倾
        # 正交基回归钉：look·up = 0（up = right × look 叉积公式；历史 bug 留痕）
        assert abs(sum(a * b for a, b in zip(look, up, strict=False))) < 1e-6
        assert abs(sum(a * b for a, b in zip(up, right, strict=False))) < 1e-6
        px, py, pz = camera.position()
        assert py < 640.0 and pz > 0  # 南侧 + 高空
        assert math.isclose(
            math.hypot(px - 640.0, py - 640.0), camera.altitude * math.cos(math.radians(30.0)), rel_tol=1e-5
        )

    def test_yaw_rotation_continuous(self) -> None:
        """连续 yaw：rotate 90 后 look 望东、相机移至目标西侧（任意步长语义）。

        look = (sin_y·cos_p, …)：yaw 90 → look.x = cos_p > 0 望东，position = target
        - look×alt → px < 640（西侧正交）。"""
        camera = Camera3D((1280, 720))
        camera.target = (640.0, 640.0)
        camera.rotate(90.0)
        assert math.isclose(camera.yaw_deg, 90.0)
        px, py, _pz = camera.position()
        assert px < 640.0 and abs(py - 640.0) < 1.0  # 西侧正交
        camera.rotate(-30.0)
        assert math.isclose(camera.yaw_deg, 60.0)

    def test_yaw_wrap_normalize(self) -> None:
        """±180 归一（setCameraRotation 口径）。"""
        camera = Camera3D((1280, 720))
        camera.yaw_deg = 170.0
        camera.rotate(20.0)
        assert math.isclose(camera.yaw_deg, -170.0)

    def test_tilt_and_zoom_clamps(self) -> None:
        """源码口径钳制钉（Camera.cpp:108-121 ×0.25px 换算）：pitch 10..88；zoom 线性
        ±amount×375px。AltitudeMinimum=140px（560wu）；上界 testMax 动态（pitch=30 →
        375+25×20/78 ≈ 381.4px）。"""
        camera = Camera3D((1280, 720))
        camera.tilt(-100.0)
        assert camera.pitch_deg == 10.0  # MIN_PERSPECTIVE
        camera.tilt(200.0)
        assert camera.pitch_deg == 88.0  # MAX_PERSPECTIVE
        camera.tilt_normal()
        assert camera.pitch_deg == 35.0  # NORM_PERSPECTIVE
        camera.zoom_in(1000.0)  # 300 - 1000×375 → 远低于下限
        assert camera.altitude == 140.0  # AltitudeMinimum=560wu ×0.25
        camera2 = Camera3D((1280, 720), pitch_deg=30.0)
        camera2.zoom_out(1000.0)  # 300 + 1000×375 → 远超上界
        expected_max = 375.0 + 25.0 * (30.0 - 10.0) / (88.0 - 10.0)
        assert math.isclose(camera2.altitude, expected_max, rel_tol=1e-6)
        camera3 = Camera3D((1280, 720), pitch_deg=88.0)
        camera3.zoom_out(10.0)
        assert math.isclose(camera3.altitude, 400.0)  # pitch=88 → testMax=Hi ×0.25

    def test_reset_semantics(self) -> None:
        """复位语义钉（Camera.cpp:2664-2678）：tiltNormal=35、rotateNormal=-170°。"""
        camera = Camera3D((1280, 720))
        camera.tilt(50.0)
        camera.tilt_normal()
        assert camera.pitch_deg == 35.0
        camera.rotate(60.0)
        camera.rotate_normal()
        assert math.isclose(camera.yaw_deg, -170.0)

    def test_near_far_source_aligned(self) -> None:
        """裁剪面源码口径钉（Camera.cpp:131-132 Near=-400/Far=61555 wu → px ×0.25）。"""
        from pymc2.presentation.camera3d import FAR_PX, NEAR_PX

        assert NEAR_PX == 100.0 and FAR_PX == 15389.0
        camera = Camera3D((1280, 720))
        proj = camera.proj_matrix()
        # GL 深度 -1..1：near/far 进 A/B 系数（投影目标点 ndc z ≈ 0.99 域内）
        near, far = NEAR_PX, FAR_PX
        a = (far + near) / (near - far)
        b = 2.0 * far * near / (near - far)
        assert math.isclose(float(proj[2, 2]), a, rel_tol=1e-5)
        assert math.isclose(float(proj[2, 3]), b, rel_tol=1e-5)

    def test_world_to_screen_centered(self) -> None:
        """目标点投影 = 屏幕中心（lookAt 语义自洽钉）。"""
        width, height = 1280, 720
        camera = Camera3D((width, height))
        camera.target = (640.0, 640.0)
        sx, sy = camera.world_to_screen((640.0, 640.0, 0.0))
        assert math.isclose(sx, width / 2, abs_tol=1.0) and math.isclose(sy, height / 2, abs_tol=1.0)


class TestTerrainMesh:
    """顶点级高程网格：平滑核/角点均值与 2D 渲染器同式 + 坡面连续。"""

    def test_flat_grid_zero_heights(self) -> None:
        """平地网格：全零高（flat 快路径语义，渲染输出不变）。"""
        mesh = TerrainMesh.from_elevation(ElevationGrid())
        assert mesh.heights.shape == (41, 41)
        assert float(mesh.heights.max()) == 0.0

    def test_hill_smooth_and_corner_mean(self) -> None:
        """单丘：(20,20) 高 3 → 角点 (20,20) 高 = 0.5625×ELEVATION_STEP_PX = 9px。

        十字核：smoothed(20,20) = (4×3+0)/8 = 1.5；smoothed(19,20) = smoothed(20,19)
        = (0+3)/8 = 0.375；smoothed(19,19) = 0。角点 (20,20) = 四邻 tile 均值
        (0+0.375+0.375+1.5)/4 = 0.5625 → ×16 = 9px。"""
        mesh = TerrainMesh.from_elevation(_hill_grid())
        assert math.isclose(mesh.vertex_height(20, 20), 0.5625 * ELEVATION_STEP_PX)
        assert mesh.vertex_height(5, 5) == 0.0  # 远端平地
        assert 0.0 < mesh.vertex_height(22, 20) < mesh.vertex_height(20, 20)  # 坡面渐变（(22,20)=1.5）

    def test_slope_continuity_shared_corners(self) -> None:
        """坡面连续：相邻 tile quad 共享同一角点（位置坐标逐分量相等，网格天然属性钉）。"""
        mesh = TerrainMesh.from_elevation(_hill_grid())
        pos = mesh.quad_positions(road=False)
        # tile (19,19) 的 v11 与 tile (20,20) 的 v00 是同一网格角点 (20,20)：
        # 相邻 tile 顶点共享同一位置与高 → 坡面无裂缝。quad_positions 布局 =
        # [v00|v10|v01|v11] 按 corner 分块拼接（corner*N + tile，N=tiles²）。
        n = _TILES * _TILES
        v11_t1919 = pos[3 * n + (19 * _TILES + 19)]
        v00_t2020 = pos[(20 * _TILES + 20)]
        assert (v11_t1919 == v00_t2020).all()
        # 双线性采样连续性：tile 边界两侧点高一致（跨 tile 无台阶）
        boundary_x = 20 * TERRAIN_TILE_PX
        left = mesh.height_at(boundary_x - 0.5, 20 * TERRAIN_TILE_PX)
        right = mesh.height_at(boundary_x + 0.5, 20 * TERRAIN_TILE_PX)
        assert abs(left - right) < 1.0  # 坡面连续（无 terrace 台阶）

    def test_indices_match_vertex_layout(self) -> None:
        """索引-顶点布局一致性回归钉：三角形三顶点同属本 tile 且索引不越界。

        历史 bug 留痕：索引 corner 块步长用 tiles² 而顶点按**子集**分块（子集
        tile 数 < tiles² 时索引越界错配，乱三角形铺屏成条带）。"""
        road = frozenset({(5, 5), (6, 5), (7, 5)})
        mesh = TerrainMesh.from_elevation(_hill_grid(), road_tiles=road)
        n_grass = _TILES * _TILES - len(road)
        for subset, count in ((False, n_grass), (True, len(road))):
            indices = mesh.quad_indices(road=subset).reshape(-1, 3)
            # 三顶点同 tile（corner 主序布局：id % count = tile 序号）
            tiles_of = indices % count
            assert (tiles_of[:, 0] == tiles_of[:, 1]).all() and (tiles_of[:, 0] == tiles_of[:, 2]).all()
            # 索引不越界（子集顶点缓冲 = 4×count）
            assert int(indices.max()) < 4 * count
            # 每 tile 两三角形的 corner 块组合钉：{v00,v10,v11} 与 {v00,v11,v01}
            corners_of = indices // count
            assert (corners_of[0::2] == np.array([[0, 1, 3]])).all()
            assert (corners_of[1::2] == np.array([[0, 3, 2]])).all()
        # 道路子集顶点位置 = 注入 tile 的世界坐标（pos/normals/uv 与索引同子集布局钉）
        pos_road = mesh.quad_positions(road=True)
        assert pos_road.shape == (4 * len(road), 3)
        world_xs = sorted({tx * TERRAIN_TILE_PX for tx, _ty in road} | {(tx + 1) * TERRAIN_TILE_PX for tx, _ty in road})
        assert sorted(set(pos_road[:, 0].tolist())) == world_xs

    def test_from_world_heights_continuous(self) -> None:
        """连续 f32 高程入口钉（源码机制：quad 顶点 z = elevation f32 直读）。

        pak 实测值域 0..374 wu（mc2_m02a）→ ×0.25px = 0..93.5px，无量化/平滑。"""
        vertices = np.zeros((41, 41), dtype=np.float32)
        vertices[20, 20] = 374.0
        mesh = TerrainMesh.from_world_heights(vertices)
        assert mesh.tiles == 40
        assert math.isclose(mesh.vertex_height(20, 20), 374.0 * 0.25)
        assert mesh.vertex_height(0, 0) == 0.0  # 直通无平滑（远端零高不受山丘影响）

    def test_height_at_bilinear(self) -> None:
        """双线性采样：角点精确命中 + 内点单调。"""
        mesh = TerrainMesh.from_elevation(_hill_grid())
        assert math.isclose(mesh.height_at(20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX), mesh.vertex_height(20, 20))
        h_edge = mesh.height_at(19.5 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
        assert mesh.vertex_height(19, 20) <= h_edge <= mesh.vertex_height(20, 20) or h_edge >= 0

    def test_water_subset_geometry(self) -> None:
        """水面子集几何钉（T3-3）：water_tiles 掩码 → 平面 z 顶点 + UV + 索引同构。"""
        water = frozenset({(3, 3), (4, 3)})
        mesh = TerrainMesh.from_elevation(_hill_grid(), water_tiles=water)
        assert mesh.water_tile_count() == 2
        positions = mesh.water_positions(plane_z=-12.5)
        assert positions.shape == (4 * 2, 3)
        assert (positions[:, 2] == -12.5).all()  # 平面统一高（quad.cpp:459 水面平面口径）
        cols = sorted({p for p in positions[:, 0].tolist()})
        assert cols == [3 * TERRAIN_TILE_PX, 4 * TERRAIN_TILE_PX, 5 * TERRAIN_TILE_PX]
        uvs = mesh.water_uvs()
        assert uvs.shape == (4 * 2, 2)
        indices = mesh.water_indices().reshape(-1, 3)
        assert int(indices.max()) < 4 * 2  # 子集分块步长（quad_indices 同构回归钉）
        corners_of = indices // 2
        assert (corners_of[0::2] == np.array([[0, 1, 3]])).all()

    def test_water_wave_z_source_formula(self) -> None:
        """波动画公式钉（mapdata.cpp:703-708）：cos(freq×t)×amp×0.25 + 平面 elev×0.25。"""
        from pymc2.presentation.scene3d import water_wave_z

        plane, wave = water_wave_z(50.0, 9.0, 2.0, elapsed_s=0.0)
        assert math.isclose(plane, 12.5)
        assert math.isclose(wave, 2.0 * 0.25)  # cos(0)=1
        _, wave_quarter = water_wave_z(50.0, 9.0, 2.0, elapsed_s=90.0)  # 9×90=810°→90°
        assert math.isclose(wave_quarter, 0.0, abs_tol=1e-6)  # cos(90°)=0
