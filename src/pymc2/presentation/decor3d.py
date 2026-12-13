"""场景静态对象 3D 渲染批（T5-3/T5-3b，docs/TRUE3D_DESIGN_20261209.md §8）。

官方语义直源（S1 考证留痕）：
- 树 = **ASE 静态交叉 quad mesh**（TC1_1.ase 实测 25 顶点 15 面，z 向高 ~120 世界
  单位）+ alpha 纹理（``*BITMAP`` → ``Data/TGL/128/A_TreeClump1.tga``）——非相机
  朝向 billboard（固定交叉几何，官方 TGL 外观链 TGLData FileName 直源）；
- 建筑（T5-3b）= 同链全 mesh（RPBuilding/GeodesicDome 等 7 类型）+ **多材质**
  （MATERIAL_LIST 逐材质 MAP_DIFFUSE→BITMAP；AseFace.mtlid 分组——
  m05 实测 ProcessingPlant/GeodesicDome 双材质，其余单材质）+ 实例朝向
  （ObjPlacement.rotation_deg，rotZ(−rot) 同机甲 model matrix 约定）；
- 贴地 z = 地形高程（mech3d.cpp:2012 ``position.z = getTerrainElevation`` 同式；
  pak placement z 为 wu 口径旁路值，不消费留痕）；
- 类型链：pak packet 1 ObjPlacement.obj_type_num → object2.pak ObjectTypeDef
  （object_class 0=树 / 1=建筑）→ appearance_name → ``Data/TGL/<name>.ase``；
- LOD 留痕：TGL ini Distance1=1000 远景换 ``<stem>L1``——v1 近景 LOD0。

渲染口径：per (类型, mtlid) 静态合批（窗内实例平移/旋转合并，一次 draw）；
alpha < 0.5 discard（alpha test 口径——无混合排序问题，深度写入正确遮挡；
建筑纹理无 alpha 时恒 1 直通无影响）。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pygame

from pymc2.infrastructure.mission_pak import (
    OBJECT_CLASS_BUILDING,
    OBJECT_CLASS_TREE,
    WORLD_UNITS_PER_VERTEX,
    MissionTerrain,
    ObjectTypeDef,
)
from pymc2.presentation.mech3d import ASE_TO_PX, MechMesh3D

_BITMAP_RE = re.compile(r'\*BITMAP\s+"(.+?)"')
_MATERIAL_BLOCK_RE = re.compile(r"\*MATERIAL\s+\d+\s*\{")


@dataclass(frozen=True)
class DecorationBatch:
    """单纹理静态对象合批：窗内实例网格合并 + 纹理（GL 上传消费）。"""

    positions: np.ndarray  # (V, 3) float32 世界 px（含贴地 z）
    normals: np.ndarray  # (V, 3) float32（实例旋转后 flat 法线）
    uvs: np.ndarray  # (V, 2) float32
    indices: np.ndarray  # (3F,) uint32
    texture: pygame.Surface  # 官方 tga（alpha 通道消费——树/贴花镂空）
    appearance: str = ""  # 外观名（观测/e2e 对焦消费；渲染不读）
    object_class: int = -1  # [ObjectClass] 类号（0 树 / 1 建筑——观测消费）


@dataclass(frozen=True)
class DecorationBuild:
    """全场景静态对象批组 + 观测计数（e2e 断言消费）。"""

    batches: tuple[DecorationBatch, ...]
    instance_count: int  # 窗内实例总数（窗外裁剪后）
    type_count: int  # 命中的外观类型数（ase+至少一个纹理齐备）


def _find_case_insensitive(directory: Path, filename: str) -> Path | None:
    """目录内大小写不敏感精确匹配文件名（TGL 文件名大小写混乱实测——TC1_1.ase/tc1_2.ini）。"""
    if not directory.is_dir():
        return None
    target = filename.lower()
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.name.lower() == target:
            return path
    return None


def _bitmap_basename(raw: str) -> str:
    """BITMAP 原值 → basename（Windows 反斜杠路径——POSIX Path.name 不切 '\\' 实测坑）。"""
    return raw.replace("\\", "/").rsplit("/", 1)[-1]


def _material_bitmaps(ase_text: str) -> tuple[str, ...]:
    """MATERIAL_LIST 逐材质 diffuse 位图 basename（MATERIAL N 平衡括号块扫描）。

    索引 = mtlid（块缺失/无 MAP_DIFFUSE → '' 占位保持对齐）；块内取
    MAP_DIFFUSE 后首个 BITMAP（树 TC1_4 双位图 = diffuse+opacity——取 diffuse）。"""
    names: list[str] = []
    for match in _MATERIAL_BLOCK_RE.finditer(ase_text):
        depth = 1
        pos = match.end()
        start = pos
        while depth and pos < len(ase_text):
            ch = ase_text[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            pos += 1
        block = ase_text[start : pos - 1]
        diffuse = re.search(r"\*MAP_DIFFUSE\s*\{", block)
        bitmap = _BITMAP_RE.search(block, diffuse.end()) if diffuse else None
        names.append(_bitmap_basename(bitmap.group(1)) if bitmap else "")
    return tuple(names)


def _texture_surface_for_ase(ase_path: Path, tgl_dir: Path) -> pygame.Surface | None:
    """ASE 首材质 diffuse 位图 → ``Data/TGL/128/<name>.tga`` 官方纹理（缺失 None）。"""
    basenames = _material_bitmaps(ase_path.read_text(errors="ignore"))
    for base in basenames:
        if not base:
            continue
        tga_path = _find_case_insensitive(tgl_dir / "128", base)
        if tga_path is not None:
            return pygame.image.load(tga_path)
    return None


def build_decoration_batches(
    tgl_root: Path,
    mission_terrain: MissionTerrain,
    type_table: dict[int, ObjectTypeDef],
    crop: tuple[int, int],
    side_tiles: int,
    height_at,
) -> DecorationBuild:
    """pak 静态对象（树+建筑）→ per (类型, mtlid) 合批（裁剪窗过滤 + 贴地/旋转合并）。

    height_at(x_px, y_px) → 贴地 z（TerrainMesh.height_at 直通）。
    坐标链：wu × ASE_TO_PX(0.25) → 全图 px，原点 = 地图中心 → 平移减 crop 原点
    （mission_pak.world_to_tile 同式：col=(x+half)/128、row=(half−y)/128）。"""
    tgl_dir = tgl_root / "Data" / "TGL"
    type_assets: dict[int, tuple[tuple[MechMesh3D, pygame.Surface], ...] | None] = {}
    grouped: dict[tuple[int, int], list[tuple[float, float, float]]] = {}
    half = mission_terrain.terrain.vertices_per_side * WORLD_UNITS_PER_VERTEX / 2.0
    crop_row, crop_col = crop
    window_px = side_tiles * ASE_TO_PX * WORLD_UNITS_PER_VERTEX  # 40 tile × 32 px
    instance_count = 0
    for placement in mission_terrain.objects:
        definition = type_table.get(placement.obj_type_num)
        if definition is None or definition.object_class not in (OBJECT_CLASS_TREE, OBJECT_CLASS_BUILDING):
            continue
        if definition.type_index not in type_assets:
            type_assets[definition.type_index] = _bake_variants(tgl_dir, definition)
        variants = type_assets[definition.type_index]
        if variants is None:
            continue
        # wu → 全图 px（×0.25）→ 裁剪窗局部 px（减 crop 原点）
        x_px = (placement.x + half) * ASE_TO_PX - crop_col * (ASE_TO_PX * WORLD_UNITS_PER_VERTEX)
        y_px = (half - placement.y) * ASE_TO_PX - crop_row * (ASE_TO_PX * WORLD_UNITS_PER_VERTEX)
        if not (0 <= x_px < window_px and 0 <= y_px < window_px):
            continue
        instance_count += 1
        for mtlid, (_mesh, _texture) in enumerate(variants):
            grouped.setdefault((definition.type_index, mtlid), []).append((x_px, y_px, placement.rotation_deg))

    batches: list[DecorationBatch] = []
    for (type_index, mtlid), instances in grouped.items():
        variants = type_assets.get(type_index)
        if variants is None or mtlid >= len(variants) or not instances:
            continue
        mesh, texture = variants[mtlid]
        batch = _merge_instances(mesh, texture, instances, height_at)
        definition = type_table[type_index]
        batches.append(replace(batch, appearance=definition.appearance_name, object_class=definition.object_class))
    return DecorationBuild(
        batches=tuple(batches),
        instance_count=instance_count,
        type_count=len({type_index for type_index, _mtlid in grouped}),
    )


def _merge_instances(
    mesh: MechMesh3D,
    texture: pygame.Surface,
    instances: list[tuple[float, float, float]],
    height_at,
) -> DecorationBatch:
    """实例平移 + rotZ(−rotation) 朝向 + 贴地 z → 单 VAO 合并数组。

    顶点/法线 xy 分量同旋转（z 不变）；贴地 z 每实例一次 height_at。"""
    per_vertex = len(mesh.positions)
    total = per_vertex * len(instances)
    positions = np.empty((total, 3), dtype=np.float32)
    normals = np.empty((total, 3), dtype=np.float32)
    offset = 0
    for x_px, y_px, rot_deg in instances:
        angle = math.radians(-rot_deg)  # rotZ(−rot)——机甲 heading 同约定
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        positions[offset : offset + per_vertex, 0] = mesh.positions[:, 0] * cos_a - mesh.positions[:, 1] * sin_a + x_px
        positions[offset : offset + per_vertex, 1] = mesh.positions[:, 0] * sin_a + mesh.positions[:, 1] * cos_a + y_px
        positions[offset : offset + per_vertex, 2] = mesh.positions[:, 2] + height_at(x_px, y_px)
        normals[offset : offset + per_vertex, 0] = mesh.normals[:, 0] * cos_a - mesh.normals[:, 1] * sin_a
        normals[offset : offset + per_vertex, 1] = mesh.normals[:, 0] * sin_a + mesh.normals[:, 1] * cos_a
        normals[offset : offset + per_vertex, 2] = mesh.normals[:, 2]
        offset += per_vertex
    return DecorationBatch(
        positions=positions,
        normals=normals,
        uvs=np.tile(mesh.uvs, (len(instances), 1)),
        indices=np.tile(mesh.indices, len(instances)).astype(np.uint32)
        + np.repeat(np.arange(len(instances), dtype=np.uint32) * per_vertex, len(mesh.indices)),
        texture=texture,
    )


def _bake_variants(tgl_dir: Path, definition: ObjectTypeDef) -> tuple[tuple[MechMesh3D, pygame.Surface], ...] | None:
    """外观类型 → per 纹理 (子网格, 纹理) 变体组；ase 缺失/零纹理 → None（降级剔除）。

    分组键 = **解析后纹理 basename**（非裸 mtlid）：mtlid 超界/无 diffuse → 回退
    首个可用 diffuse（TC1_1 实测 mtlid {0:12, 2:3} 而材质表仅 1 项——树干面回退
    树冠纹理，官方单材质回退语义）；同纹理多 mtlid 面合并（全 faces 保全）；
    材质存在但零面引用 → 无变体（GeodesicDome Windowback 实测留痕）。"""
    from pymc2.infrastructure.ase_parser import AseFace, AseMeshNode, parse_ase

    ase_path = _find_case_insensitive(tgl_dir, f"{definition.appearance_name}.ase")
    if ase_path is None:
        return None
    basenames = _material_bitmaps(ase_path.read_text(errors="ignore"))
    fallback = next((base for base in basenames if base), "")
    if not fallback:
        return None
    scene = parse_ase(ase_path)
    grouped_faces: dict[str, dict[str, tuple[AseMeshNode, list[AseFace]]]] = {}
    for node in scene.nodes:
        for face in node.faces:
            has_own = face.mtlid < len(basenames) and basenames[face.mtlid]
            base = basenames[face.mtlid] if has_own else fallback
            entry = grouped_faces.setdefault(base, {}).setdefault(node.name, (node, []))
            entry[1].append(face)
    variants: list[tuple[MechMesh3D, pygame.Surface]] = []
    for base, nodes_map in grouped_faces.items():
        tga_path = _find_case_insensitive(tgl_dir / "128", base)
        if tga_path is None:
            continue
        sub_nodes = tuple(replace(node, faces=tuple(faces)) for node, faces in nodes_map.values())
        variants.append((MechMesh3D.from_nodes(sub_nodes), pygame.image.load(tga_path)))
    return tuple(variants) or None
