"""场景静态对象 3D 渲染批（T5-3，docs/TRUE3D_DESIGN_20261209.md §8）。

官方语义直源（S1 考证留痕）：
- 树 = **ASE 静态交叉 quad mesh**（TC1_1.ase 实测 25 顶点 15 面，z 向高 ~120 世界
  单位）+ alpha 纹理（``*BITMAP`` → ``Data/TGL/128/A_TreeClump1.tga``）——非相机
  朝向 billboard（固定交叉几何，官方 TGL 外观链 TGLData FileName 直源）；
- 贴地 z = 地形高程（mech3d.cpp:2012 ``position.z = getTerrainElevation`` 同式；
  pak placement z 为 wu 口径旁路值，不消费留痕）；
- 类型链：pak packet 1 ObjPlacement.obj_type_num → object2.pak ObjectTypeDef
  （object_class==0 树）→ appearance_name → ``Data/TGL/<name>.ase``；
- LOD 留痕：TGL ini Distance1=1000 远景换 ``<stem>L1``——v1 近景 LOD0；
- 建筑留痕：object_class==1 全 mesh 多纹理链 → T5-3b。

渲染口径：per 纹理静态合批（窗内实例平移合并，一次 draw）；alpha < 0.5 discard
（alpha test 口径——无混合排序问题，深度写入正确遮挡）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pygame

from pymc2.infrastructure.mission_pak import (
    OBJECT_CLASS_TREE,
    WORLD_UNITS_PER_VERTEX,
    MissionTerrain,
    ObjectTypeDef,
    load_object_types,
)
from pymc2.presentation.mech3d import ASE_TO_PX, MechMesh3D

_BITMAP_RE = re.compile(r'\*BITMAP\s+"(.+?)"')


@dataclass(frozen=True)
class DecorationBatch:
    """单纹理静态对象合批：窗内实例网格合并 + 纹理（GL 上传消费）。"""

    positions: np.ndarray  # (V, 3) float32 世界 px（含贴地 z）
    normals: np.ndarray  # (V, 3) float32（mesh flat 法线共享）
    uvs: np.ndarray  # (V, 2) float32
    indices: np.ndarray  # (3F,) uint32
    texture: pygame.Surface  # 官方 tga（alpha 通道消费）


@dataclass(frozen=True)
class DecorationBuild:
    """全场景静态对象批组 + 观测计数（e2e 断言消费）。"""

    batches: tuple[DecorationBatch, ...]
    instance_count: int  # 窗内实例总数（窗外裁剪后）
    type_count: int  # 命中的外观类型数（ase+纹理齐备）


def _find_case_insensitive(directory: Path, filename: str) -> Path | None:
    """目录内大小写不敏感精确匹配文件名（TGL 文件名大小写混乱实测——TC1_1.ase/tc1_2.ini）。"""
    if not directory.is_dir():
        return None
    target = filename.lower()
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.name.lower() == target:
            return path
    return None


def _texture_surface_for_ase(ase_path: Path, tgl_dir: Path) -> pygame.Surface | None:
    """ASE ``*BITMAP`` basename → ``Data/TGL/128/<name>.tga`` 官方纹理（缺失 None）。"""
    match = _BITMAP_RE.search(ase_path.read_text(errors="ignore"))
    if match is None:
        return None
    # basename 切分须兼容 Windows 反斜杠路径（原值 = 构建机绝对路径 \\aas1\mc2\...；
    # POSIX Path.name 不切 '\'——实测坑留痕）。
    bitmap_name = match.group(1).replace("\\", "/").rsplit("/", 1)[-1]
    tga_path = _find_case_insensitive(tgl_dir / "128", bitmap_name)
    if tga_path is None:
        return None
    return pygame.image.load(tga_path)


def build_decoration_batches(
    tgl_root: Path,
    mission_terrain: MissionTerrain,
    type_table: dict[int, ObjectTypeDef],
    crop: tuple[int, int],
    side_tiles: int,
    height_at,
) -> DecorationBuild:
    """pak 静态对象 → per 纹理合批（裁剪窗过滤 + 贴地平移合并）。

    height_at(x_px, y_px) → 贴地 z（TerrainMesh.height_at 直通）。
    坐标链：wu × ASE_TO_PX(0.25) → 全图 px，原点 = 地图中心 → 平移减 crop 原点
    （mission_pak.world_to_tile 同式：col=(x+half)/128、row=(half−y)/128）。"""
    type_assets: dict[int, tuple[MechMesh3D, pygame.Surface] | None] = {}
    grouped: dict[int, list[tuple[float, float]]] = {}
    half = mission_terrain.terrain.vertices_per_side * WORLD_UNITS_PER_VERTEX / 2.0
    crop_row, crop_col = crop
    window_px = side_tiles * ASE_TO_PX * WORLD_UNITS_PER_VERTEX  # 40 tile × 32 px
    instance_count = 0
    for placement in mission_terrain.objects:
        definition = type_table.get(placement.obj_type_num)
        if definition is None or definition.object_class != OBJECT_CLASS_TREE:
            continue
        if definition.type_index not in type_assets:
            type_assets[definition.type_index] = _bake_type(tgl_root, definition)
        baked = type_assets[definition.type_index]
        if baked is None:
            continue
        # wu → 全图 px（×0.25）→ 裁剪窗局部 px（减 crop 原点）
        x_px = (placement.x + half) * ASE_TO_PX - crop_col * (ASE_TO_PX * WORLD_UNITS_PER_VERTEX)
        y_px = (half - placement.y) * ASE_TO_PX - crop_row * (ASE_TO_PX * WORLD_UNITS_PER_VERTEX)
        if not (0 <= x_px < window_px and 0 <= y_px < window_px):
            continue
        grouped.setdefault(definition.type_index, []).append((x_px, y_px))
        instance_count += 1

    batches: list[DecorationBatch] = []
    for obj_type_num, instances in grouped.items():
        baked = type_assets.get(obj_type_num)
        if baked is None or not instances:
            continue
        mesh, texture = baked
        per_vertex = len(mesh.positions)
        total = per_vertex * len(instances)
        positions = np.empty((total, 3), dtype=np.float32)
        offset = 0
        for x_px, y_px in instances:
            positions[offset : offset + per_vertex, 0] = mesh.positions[:, 0] + x_px
            positions[offset : offset + per_vertex, 1] = mesh.positions[:, 1] + y_px
            positions[offset : offset + per_vertex, 2] = mesh.positions[:, 2] + height_at(x_px, y_px)
            offset += per_vertex
        batches.append(
            DecorationBatch(
                positions=positions,
                normals=np.tile(mesh.normals, (len(instances), 1)),
                uvs=np.tile(mesh.uvs, (len(instances), 1)),
                indices=np.tile(mesh.indices, len(instances)).astype(np.uint32)
                + np.repeat(np.arange(len(instances), dtype=np.uint32) * per_vertex, len(mesh.indices)),
                texture=texture,
            )
        )
    return DecorationBuild(
        batches=tuple(batches),
        instance_count=instance_count,
        type_count=len(grouped),
    )


def _bake_type(tgl_root: Path, definition: ObjectTypeDef) -> tuple[MechMesh3D, pygame.Surface] | None:
    """外观类型 → (网格, 纹理)；ase/纹理缺一 → None（该类型静默剔除——降级口径）。"""
    from pymc2.infrastructure.ase_parser import parse_ase

    ase_path = _find_case_insensitive(tgl_root / "Data" / "TGL", f"{definition.appearance_name}.ase")
    if ase_path is None:
        return None
    texture = _texture_surface_for_ase(ase_path, tgl_root / "Data" / "TGL")
    if texture is None:
        return None
    mesh = MechMesh3D.from_nodes(parse_ase(ase_path).nodes)
    return mesh, texture


def load_type_table(object_pak_path: Path) -> dict[int, ObjectTypeDef]:
    """object2.pak 类型表直通（renderer3d 侧单一入口——测试替身友好）。"""
    return load_object_types(object_pak_path)
