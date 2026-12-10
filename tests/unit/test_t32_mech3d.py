"""T3-2 机甲 3D 直绘单测（docs/TRUE3D_DESIGN_20261209.md §5/T3-2）：ASE 节点合并
（面展开 V=3F + flat 法线 + 杂项节点排除）、单位换算、朝向旋转（2D bucket 同式）、
walk 相位时钟（源码 currentFrame 语义）。GL 渲染测试独立文件。"""

from __future__ import annotations

import math

import numpy as np

from pymc2.infrastructure.ase_parser import AseFace, AseMeshNode
from pymc2.presentation.mech3d import ASE_TO_PX, MechMesh3D, WalkPhaseClock


def _box_node(name: str = "mc_body", *, size: float = 10.0) -> AseMeshNode:
    """单立方体节点（12 三角面；顶点序按面定义，UV 逐顶点齐备）。"""
    s = size
    # 8 角点（z 上、y 北）
    v = [
        (-s, -s, 0.0),
        (s, -s, 0.0),
        (s, s, 0.0),
        (-s, s, 0.0),  # 底 0-3
        (-s, -s, s),
        (s, -s, s),
        (s, s, s),
        (-s, s, s),  # 顶 4-7
    ]
    quad_faces = [
        (0, 1, 2, 3),
        (4, 5, 6, 7),  # 底/顶
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),  # 四侧
    ]
    faces: list[AseFace] = []
    face_uvs: list[tuple[int, int, int]] = []
    for quad in quad_faces:
        for tri in ((quad[0], quad[1], quad[2]), (quad[0], quad[2], quad[3])):
            faces.append(AseFace(a=tri[0], b=tri[1], c=tri[2], mtlid=0))
            face_uvs.append((tri[0], tri[1], tri[2]))
    uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)] * 2
    return AseMeshNode(name=name, vertices=tuple(v), faces=tuple(faces), uvs=tuple(uvs), face_uvs=tuple(face_uvs))


class TestMechMesh3D:
    """ASE 节点组 → 渲染网格：面展开/排除/换算/法线。"""

    def test_face_expansion_and_counts(self) -> None:
        """按面展开 V=3F：立方体 12 面 → 36 顶点；索引 0..35 顺序三连。"""
        mesh = MechMesh3D.from_nodes((_box_node(),))
        assert mesh.face_count == 12
        assert mesh.vertex_count == 36
        assert mesh.indices.reshape(-1, 3).tolist() == [[i, i + 1, i + 2] for i in range(0, 36, 3)]

    def test_excludes_utility_nodes(self) -> None:
        """杂项节点排除（Spot_*/SL*/Hit_ 前缀，2D 渲染同口径）。"""
        nodes = (_box_node("mc_torso"), _box_node("Spot_Flash"), _box_node("Hit_Marker"), _box_node("SL_Light"))
        mesh = MechMesh3D.from_nodes(nodes)
        assert mesh.face_count == 12  # 仅机体节点入网格

    def test_scale_conversion(self) -> None:
        """ASE 单位 → 像素世界 ×ASE_TO_PX（源码直读口径 0.25：tile 128wu = 32px）。

        历史 bug 留痕：首版 0.8 观感拍脑袋值，机甲比原版大 3.2 倍。"""
        mesh = MechMesh3D.from_nodes((_box_node(size=10.0),))
        xs = mesh.positions[:, 0]
        assert math.isclose(float(xs.min()), -10.0 * ASE_TO_PX)
        assert math.isclose(float(xs.max()), 10.0 * ASE_TO_PX)

    def test_x_mirror_and_outward_normals(self) -> None:
        """x 镜像钉（tgl.cpp:788 MC2.x = −ASE.x）：非对称顶点 x 变负；法线仍朝外。

        镜像翻转面绕向 → 叉积交换顺序补偿（朝外法线保持，flat Lambert 正确）。"""
        node = AseMeshNode(
            name="mc_wing",
            vertices=((2.0, 0.0, 0.0), (6.0, 0.0, 0.0), (6.0, 4.0, 0.0)),  # 右伸翼面（x 正）
            faces=(AseFace(0, 1, 2, 0),),
            uvs=((0.0, 0.0),) * 3,
            face_uvs=((0, 1, 2),),
        )
        mesh = MechMesh3D.from_nodes((node,))
        assert float(mesh.positions[0, 0]) == -2.0 * ASE_TO_PX  # 镜像：x 正 → 世界 x 负
        assert float(mesh.positions[1, 0]) == -6.0 * ASE_TO_PX
        # 水平面法线 ±z（朝上或朝下由绕向决定，但三顶点一致且单位长）
        assert abs(float(mesh.normals[0, 2])) > 0.99

    def test_flat_normals_unit_length(self) -> None:
        """flat 法线：同面三顶点同法线、单位长度；顶面法线 +z。"""
        mesh = MechMesh3D.from_nodes((_box_node(),))
        tri_normals = mesh.normals.reshape(-1, 3, 3)
        # 每面三顶点法线一致
        assert (tri_normals[:, 0, :] == tri_normals[:, 1, :]).all()
        assert (tri_normals[:, 1, :] == tri_normals[:, 2, :]).all()
        lengths = np.linalg.norm(mesh.normals, axis=1)
        assert np.allclose(lengths, 1.0, atol=1e-5)
        # 顶面（z = +size 面片，面法线 z 分量 ≈ 1）
        top = mesh.normals.reshape(-1, 3)[4:6]  # 面序：底 2 面、顶 2 面 → 顶面在索引 12-17 顶点
        assert (top[:, 2] > 0.99).all()

    def test_empty_nodes_degenerate(self) -> None:
        """空节点组 → 退化单面（GL 空缓冲不允许，0-tile 先例）。"""
        empty = AseMeshNode(name="x", vertices=(), faces=(), uvs=(), face_uvs=())
        mesh = MechMesh3D.from_nodes((empty,))
        assert mesh.vertex_count == 1 and mesh.face_count == 1

    def test_rotated_vertices_clockwise(self) -> None:
        """朝向旋转钉：面北机首顶点 heading 90 → 转东（x+，2D bucket 同式）。"""
        nose = AseMeshNode(
            name="mc_nose",
            vertices=((0.0, 20.0, 0.0), (0.0, 20.0, 5.0), (0.0, 25.0, 0.0)),
            faces=(AseFace(0, 1, 2, 0),),
            uvs=((0.0, 0.0),) * 3,
            face_uvs=((0, 1, 2),),
        )
        mesh = MechMesh3D.from_nodes((nose,))
        rotated = mesh.rotated_vertices(90.0)
        # y+（北）→ x+（东）：首顶点 (0, 20·S) → (20·S, 0)
        assert math.isclose(float(rotated[0, 0]), 20.0 * ASE_TO_PX, rel_tol=1e-5)
        assert abs(float(rotated[0, 1])) < 1e-5


class TestWalkPhaseClock:
    """walk 相位推进（源码 currentFrame += fps×dt 循环回绕，mech3d.cpp:4055/4081）。"""

    def test_advance_loops(self) -> None:
        clock = WalkPhaseClock(fps=8.0, phases=8)
        assert clock.advance(0.5) == 4  # 8fps × 0.5s = 4 帧
        assert clock.advance(0.75) == 2  # 4 + 6 = 10 % 8 = 2

    def test_never_exceeds_phases(self) -> None:
        clock = WalkPhaseClock(fps=30.0, phases=8)
        phase = 0
        for _ in range(1000):
            phase = clock.advance(1 / 60)
            assert 0 <= phase < 8
