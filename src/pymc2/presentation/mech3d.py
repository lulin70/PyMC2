"""机甲 ASE 3D 直绘（T3 波 T3-2，docs/TRUE3D_DESIGN_20261209.md §5/T3-2）。

源码语义对照（mech3d.cpp 实证，设计 §8 T3-2 考证条目）：
- 实时任意角 yaw 旋转（mech3d.cpp:2503 ``EulerAngles(0, rotation×DEG2RAD, 0)``，
  rotation ±180 归一 L1854-1858）——3D 直绘用连续 model matrix，16 朝向桶仅为
  2D 预烘焙口径；
- 贴地：``position.z = land->getTerrainElevation(...)``（L2012）→ 调用方以
  ``TerrainMesh.height_at`` 供 z；
- 动画：gesture 帧 ``currentFrame += frameRate×dt`` 循环回绕（L4055/4072/4081）；
  walk 相位组复用 W5 ``bake_walk_mesh_phases``（8 相位 delta 变换）——每相位
  合并顶点成独立网格，绘制时按相位选 VAO（顶点零重传）。

坐标/单位约定（源码 tgl.cpp:788-795 实证，2026-12-10 review 修正）：
- ASE 顶点**直读无缩放**：1 ASE 单位 = 1 MC2 世界单位（Madcat 高 52.8 单位 =
  10.5m @ worldUnitsPerMeter=5.01，Terrain.cpp:63）；像素世界换算 tile 128wu =
  32px → **ASE_TO_PX = 0.25**（历史 bug 留痕：首版 0.8 观感拍脑袋值，机甲比
  原版大 3.2 倍）；
- 轴映射：MUNGA 基坐标 UP_AXIS=Y_Axis（Stuff/Vector3D.hpp:50）+ MadCat.ase 实测
  z-up（脚部顶点第三列贴地 1.09、高度 span 52.8 在 z 列）+ tgl.cpp 映射组合 →
  等价**直通 (x, y, z) 且 x 取负**（MC2.x = −ASE.x，tgl.cpp:788 左右镜像）；
  机首 = ASE y+（北）与 2D mesh_render 约定一致；
- 杂项节点排除同 2D（EXCLUDED_NODE_PREFIXES：灯光体积/命中标记非机体部件）。
"""

from __future__ import annotations

import math

import numpy as np

from pymc2.infrastructure.ase_parser import AseMeshNode
from pymc2.infrastructure.mesh_render import EXCLUDED_NODE_PREFIXES

# tile 128 世界单位 = 32px → 1 wu = 0.25px（源码直读口径，tgl.cpp 无缩放实证）
WU_TO_PX = 0.25
ASE_TO_PX = WU_TO_PX  # ASE 单位 = 世界单位 → 同一换算

WALK_PHASE_COUNT = 8  # bake_walk_mesh_phases 缺省相位数（W5 口径）
WALK_PHASE_FPS = 30.0  # 源码 mechFrameRate 缺省 30fps（mech3d.cpp:1298；实际随 gesture）


def _is_body_part(node: AseMeshNode) -> bool:
    """机体部件判定：排除灯光体积/命中标记前缀（2D 渲染同口径）且网格非空。"""
    name = node.name.lower()
    return not name.startswith(EXCLUDED_NODE_PREFIXES) and bool(node.vertices) and bool(node.faces)


class MechMesh3D:
    """ASE 网格节点组 → 单一 3D 渲染网格（合并顶点 + flat 面法线 + 索引）。

    flat 法线：机甲机械体块观感强（面级光照，与 2D 平面着色同风格）；顶点级
    平滑法线留作后续观感迭代。顶点按 ASE (x, y, z) 直通世界坐标（y+ 北、z 上）。
    """

    def __init__(
        self,
        positions: np.ndarray,
        normals: np.ndarray,
        uvs: np.ndarray,
        indices: np.ndarray,
    ) -> None:
        self.positions = positions  # (V, 3) float32
        self.normals = normals  # (V, 3) float32（flat：同面三顶点同法线）
        self.uvs = uvs  # (V, 2) float32
        self.indices = indices  # (3F,) uint32

    @property
    def face_count(self) -> int:
        return int(len(self.indices) // 3)

    @property
    def vertex_count(self) -> int:
        return int(len(self.positions))

    @classmethod
    def from_nodes(cls, nodes: tuple[AseMeshNode, ...], *, scale: float = ASE_TO_PX) -> MechMesh3D:
        """ASE 节点组 → 合并网格（杂项节点排除；**按面展开顶点** V=3F）。

        面展开原因：ASE 顶点/UV 独立索引（MAX TVERT ≠ VERTEX），同顶点跨面异 UV
        时共享顶点会错贴图——按面展开天然 flat 法线 + 每顶点独立 UV（机甲机械
        体块观感强，与 2D 平面着色同风格）。"""
        positions: list[tuple[float, float, float]] = []
        normals: list[tuple[float, float, float]] = []
        uvs: list[tuple[float, float]] = []
        indices: list[int] = []
        for node in nodes:
            if not _is_body_part(node):
                continue
            # 世界顶点先镜像换算（MC2.x = −ASE.x，tgl.cpp:788）→ 法线用世界顶点
            # 计算（镜像翻转绕向，法线随之正确朝外）。
            world = np.array([(-x * scale, y * scale, z * scale) for x, y, z in node.vertices], dtype=np.float32)
            for face_index, face in enumerate(node.faces):
                va = world[face.a] - world[face.c]
                vb = world[face.b] - world[face.c]
                # x 镜像翻转面绕向（MAX 逆时针 → 世界顺时针）→ 叉积交换顺序补偿，
                # 法线保持朝外（flat Lambert 朝向正确）。
                normal = np.cross(vb, va)
                length = float(np.linalg.norm(normal))
                if length <= 1e-8:  # 退化面（共线顶点）→ 竖直向上占位（视觉零贡献）
                    normal = np.array([0.0, 0.0, 1.0])
                    length = 1.0
                n = (normal / length).tolist()
                tri_uv = node.face_uvs[face_index] if face_index < len(node.face_uvs) else (0, 0, 0)
                base = len(positions)
                for vertex_index, uv_index in zip((face.a, face.b, face.c), tri_uv, strict=False):
                    positions.append(tuple(world[vertex_index]))
                    normals.append(n)
                    uv = node.uvs[uv_index] if uv_index < len(node.uvs) else (0.0, 0.0)
                    uvs.append((uv[0], uv[1]))
                indices.extend((base, base + 1, base + 2))
        if not positions:  # 空网格退化单面（GL 空缓冲不允许——0-tile 先例）
            positions = [(0.0, 0.0, 0.0)]
            normals = [(0.0, 0.0, 1.0)]
            uvs = [(0.0, 0.0)]
            indices = [0, 0, 0]
        return cls(
            positions=np.array(positions, dtype=np.float32),
            normals=np.array(normals, dtype=np.float32),
            uvs=np.array(uvs, dtype=np.float32),
            indices=np.array(indices, dtype=np.uint32),
        )

    def rotated_vertices(self, heading_deg: float) -> np.ndarray:
        """顶点绕 z 轴旋转 −heading（2D bucket 约定：北→东→南→西 顺时针）。

        与 mesh_render._rotated_vertices 同式（CPU 口径供测试钉；GL 路径走
        model matrix，语义一致）。"""
        angle = math.radians(-heading_deg)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        rot = np.array([[cos_a, -sin_a, 0.0], [sin_a, cos_a, 0.0], [0.0, 0.0, 1.0]], dtype=np.float32)
        return self.positions @ rot.T


class WalkPhaseClock:
    """walk 相位推进（源码 currentFrame 语义：fps×dt 连续推进，循环取模）。

    相位 → bake_walk_mesh_phases 组索引（8 相位一个完整步态循环）。"""

    def __init__(self, *, fps: float = WALK_PHASE_FPS, phases: int = WALK_PHASE_COUNT) -> None:
        self.fps = fps
        self.phases = phases
        self.frame = 0.0  # 连续帧（源码 currentFrame 口径）

    def advance(self, dt: float) -> int:
        """推进 dt 秒 → 当前相位索引（循环回绕，源码 L4081 同式）。"""
        self.frame = (self.frame + self.fps * dt) % self.phases
        return int(self.frame)
