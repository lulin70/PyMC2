"""T5-3/T5-3b 场景静态对象合批单测（docs/TRUE3D_DESIGN_20261209.md §8）。

纯逻辑钉（CI 可跑）：Windows 反斜杠 BITMAP basename、多材质块扫描、合批
裁剪窗/贴地/旋转/索引偏移、非对象类剔除（monkeypatch 烘焙）。真资产钉
（本地取证）：TC1_1 烘焙、GeodesicDome 双材质变体、m04/m05 批计数。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygame
import pytest

from pymc2.infrastructure.mission_pak import (
    OBJECT_CLASS_MECH,
    MissionTerrain,
    ObjectTypeDef,
    ObjPlacement,
    TerrainGrid,
    TerrainTile,
)
from pymc2.presentation.decor3d import (
    DecorationBuild,
    _material_bitmaps,
    _texture_surface_for_ase,
    build_decoration_batches,
)
from pymc2.presentation.mech3d import MechMesh3D

_ASSET_ROOT = Path.home() / ".pymc2/mc2-assets"
_require_asset = pytest.mark.skipif(
    not (_ASSET_ROOT / "Data/TGL/TC1_1.ase").exists(),
    reason="无真实 MC2 资产环境（CI 跳过；本地取证）",
)


@pytest.fixture()
def pygame_display():
    """dummy 视频栈（pygame.image.load 前置条件；CI 与本地同口径）。"""
    pygame.init()
    pygame.display.set_mode((64, 64))
    try:
        yield
    finally:
        pygame.quit()


def _mesh_2tri() -> MechMesh3D:
    """双三角最小网格（6 顶点；旋转/偏移断言可手算）。"""
    return MechMesh3D(
        positions=np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=np.float32),
        normals=np.tile(np.array([[0, 0, 1]], dtype=np.float32), (6, 1)),
        uvs=np.zeros((6, 2), dtype=np.float32),
        indices=np.array([0, 1, 2, 3, 4, 5], dtype=np.uint32),
    )


def _terrain(side_tiles: int = 8) -> MissionTerrain:
    tiles = tuple(
        tuple(TerrainTile(elevation=0.0, texture_id=None, terrain_type=None) for _ in range(side_tiles))
        for _ in range(side_tiles)
    )
    grid = TerrainGrid(vertices_per_side=side_tiles + 1, tiles=tiles)
    return MissionTerrain(terrain=grid, objects=())


class TestBitmapBasename:
    """ASE BITMAP 链钉：Windows 反斜杠 basename（POSIX Path.name 不切 '\\' 实测坑）。"""

    def test_windows_path_basename(self, tmp_path: Path, pygame_display) -> None:
        ase = tmp_path / "tree1.ase"
        ase.write_text(
            "*MATERIAL_LIST {\n*MATERIAL_COUNT 1\n*MATERIAL 0 {\n"
            '*MAP_DIFFUSE {\n*BITMAP "\\\\aas1\\mc2\\Art\\MC2_Trees\\A_TreeClump1.tga"\n}\n}\n}',
            encoding="ascii",
        )
        tex_dir = tmp_path / "128"
        tex_dir.mkdir()
        surface = pygame.Surface((16, 16), pygame.SRCALPHA)
        pygame.image.save(surface, str(tex_dir / "A_TreeClump1.tga"))
        loaded = _texture_surface_for_ase(ase, tmp_path)
        assert loaded is not None
        assert loaded.get_size() == (16, 16)

    def test_missing_texture_returns_none(self, tmp_path: Path, pygame_display) -> None:
        ase = tmp_path / "tree1.ase"
        ase.write_text(
            '*MATERIAL 0 {\n*MAP_DIFFUSE {\n*BITMAP "\\\\srv\\gone.tga"\n}\n}',
            encoding="ascii",
        )
        (tmp_path / "128").mkdir()
        assert _texture_surface_for_ase(ase, tmp_path) is None


class TestMaterialBitmaps:
    """多材质块扫描钉（*MATERIAL N 平衡括号块 → MAP_DIFFUSE bitmap 序列）。"""

    def test_two_materials(self) -> None:
        text = (
            "*MATERIAL_LIST {\n"
            "\t*MATERIAL_COUNT 2\n"
            "\t*MATERIAL 0 {\n"
            "\t\t*MAP_DIFFUSE {\n"
            '\t\t\t*BITMAP "\\\\srv\\a.tga"\n'
            "\t\t}\n"
            "\t}\n"
            "\t*MATERIAL 1 {\n"
            "\t\t*MAP_DIFFUSE {\n"
            '\t\t\t*BITMAP "\\\\srv\\b.tga"\n'
            "\t\t}\n"
            "\t}\n"
            "}"
        )
        assert _material_bitmaps(text) == ("a.tga", "b.tga")

    def test_missing_diffuse_placeholder(self) -> None:
        text = (
            '*MATERIAL 0 {\n\t*MAP_DIFFUSE {\n\t\t*BITMAP "x.tga"\n\t}\n}\n'
            "*MATERIAL 1 {\n\t*MATERIAL_AMBIENT 0.1 0.1 0.1\n}\n"
        )
        assert _material_bitmaps(text) == ("x.tga", "")

    def test_second_bitmap_in_block_is_opacity(self) -> None:
        # 树 TC1_4 双位图（diffuse+opacity）——取 MAP_DIFFUSE 后首个
        text = (
            '*MATERIAL 0 {\n\t*MAP_DIFFUSE {\n\t\t*BITMAP "d.tga"\n\t}\n\t*MAP_OPACITY {\n\t\t*BITMAP "o.tga"\n\t}\n}\n'
        )
        assert _material_bitmaps(text) == ("d.tga",)


class TestBuildBatches:
    """合批纯逻辑钉：裁剪窗/贴地/旋转/索引偏移/类过滤（monkeypatch 烘焙）。"""

    @pytest.fixture()
    def baked_tree(self, monkeypatch: pytest.MonkeyPatch, pygame_display) -> ObjectTypeDef:
        definition = ObjectTypeDef(type_index=42, object_class=0, name="tc1_1", appearance_name="tc1_1")
        monkeypatch.setattr(
            "pymc2.presentation.decor3d._bake_variants",
            lambda tgl_dir, d: ((_mesh_2tri(), pygame.Surface((4, 4))),),
        )
        return definition

    def test_crop_filter_and_grounding(self, tmp_path: Path, baked_tree: ObjectTypeDef) -> None:
        terrain = _terrain()
        # half = 9×128/2 = 576 wu。窗 (0,0) 40 tile = 1280px > 全图（8 tile = 256px）→ 全在窗内。
        placements = (ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0), ObjPlacement(42, 128.0, -128.0, 0.0, 0.0, 0, 0, 0))
        mission = MissionTerrain(terrain=terrain.terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {42: baked_tree}, (0, 0), 40, lambda x, y: 7.0)
        assert isinstance(build, DecorationBuild)
        assert build.instance_count == 2
        assert build.type_count == 1
        assert len(build.batches) == 1
        batch = build.batches[0]
        assert len(batch.positions) == 12  # 2 实例 × 6 顶点
        # 实例 1：x=0 wu → (0+576)×0.25 = 144px；y=0 → 144px；rot=0 → 顶点原样
        assert batch.positions[0, 0] == pytest.approx(144.0)
        assert batch.positions[0, 1] == pytest.approx(144.0)
        assert batch.positions[0, 2] == pytest.approx(7.0)
        # 实例 2：x=128 wu → 176px；y=−128 → 176px
        assert batch.positions[6, 0] == pytest.approx(176.0)
        assert batch.positions[6, 1] == pytest.approx(176.0)

    def test_rotation_90_transforms_vertices(self, tmp_path: Path, baked_tree: ObjectTypeDef) -> None:
        placements = (ObjPlacement(42, 0.0, 0.0, 0.0, 90.0, 0, 0, 0),)
        mission = MissionTerrain(terrain=_terrain().terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {42: baked_tree}, (0, 0), 40, lambda x, y: 0.0)
        batch = build.batches[0]
        # rotZ(−90)：cos=0/sin=−1 → 局部 (1,0,0) → (0,−1,0)；实例位 (144,144)
        assert batch.positions[1, 0] == pytest.approx(144.0)
        assert batch.positions[1, 1] == pytest.approx(143.0)

    def test_out_of_window_culled(self, tmp_path: Path, baked_tree: ObjectTypeDef) -> None:
        placements = (
            ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),  # tile (0,0) 窗内
            ObjPlacement(42, 4992.0, 4992.0, 0.0, 0.0, 0, 0, 0),  # (5568)×0.25=1392 > 1280 窗外
        )
        mission = MissionTerrain(terrain=_terrain().terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {42: baked_tree}, (0, 0), 40, lambda x, y: 0.0)
        assert build.instance_count == 1

    def test_building_class_included_mech_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pygame_display
    ) -> None:
        building = ObjectTypeDef(type_index=357, object_class=1, name="b", appearance_name="b")
        mech = ObjectTypeDef(type_index=10, object_class=OBJECT_CLASS_MECH, name="m", appearance_name="m")
        monkeypatch.setattr(
            "pymc2.presentation.decor3d._bake_variants",
            lambda tgl_dir, d: ((_mesh_2tri(), pygame.Surface((4, 4))),),
        )
        placements = (
            ObjPlacement(357, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),
            ObjPlacement(10, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),
        )
        mission = MissionTerrain(terrain=_terrain().terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {357: building, 10: mech}, (0, 0), 40, lambda x, y: 0.0)
        assert build.instance_count == 1  # 机甲类不进装饰批（走机甲管线）
        assert build.type_count == 1

    def test_index_offsets_per_instance(self, tmp_path: Path, baked_tree: ObjectTypeDef) -> None:
        placements = (
            ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),
            ObjPlacement(42, 128.0, 128.0, 0.0, 0.0, 0, 0, 0),
        )
        mission = MissionTerrain(terrain=_terrain().terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {42: baked_tree}, (0, 0), 40, lambda x, y: 0.0)
        indices = build.batches[0].indices
        assert indices[:6].tolist() == [0, 1, 2, 3, 4, 5]
        assert indices[6:].tolist() == [6, 7, 8, 9, 10, 11]  # 实例 2 = 实例 1 + per_vertex(6)


@_require_asset
class TestDecorRealAssets:
    """真资产钉：TC1_1 烘焙、GeodesicDome 双材质、m04/m05 批计数（本地取证）。"""

    def test_tc1_1_single_variant(self, pygame_display) -> None:
        from pymc2.presentation.decor3d import _bake_variants

        definition = ObjectTypeDef(type_index=531, object_class=0, name="tc1_1", appearance_name="tc1_1")
        variants = _bake_variants(_ASSET_ROOT / "Data" / "TGL", definition)
        assert variants is not None and len(variants) == 1
        mesh, texture = variants[0]
        # 15 面全保（mtlid 2 树干面回退 mtlid 0 树冠纹理——官方单材质回退语义）
        assert mesh.face_count == 15
        assert texture.get_size() == (128, 128)  # A_TreeClump1.tga

    def test_geodesic_dome_face_complete(self, pygame_display) -> None:
        from pymc2.presentation.decor3d import _bake_variants

        definition = ObjectTypeDef(type_index=260, object_class=1, name="GeodesicDome", appearance_name="GeodesicDome")
        variants = _bake_variants(_ASSET_ROOT / "Data" / "TGL", definition)
        assert variants is not None and len(variants) == 1  # 全部面 mtlid=0（Windowback 材质零面引用留痕）
        mesh, texture = variants[0]
        assert mesh.face_count == 147  # GeodesicDome.ase 实测面数
        assert texture.get_size() == (128, 128)

    def test_m04_batches_with_buildings(self, pygame_display) -> None:
        from pymc2.infrastructure.mission_pak import load_mission_pak, load_object_types

        mission = load_mission_pak(_ASSET_ROOT / "Data/Missions/mc2_m04.pak")
        types = load_object_types(_ASSET_ROOT / "Data/Objects/object2.pak")
        build = build_decoration_batches(_ASSET_ROOT, mission, types, (13, 24), 40, lambda x, y: 0.0)
        # m04 实测：裁剪窗 (13,24) 391 实例（69 建筑 + 树）/ 27 类型 / 27 批
        # （回退合并后：mtlid 无材质面 → 首个可用 diffuse 同纹理合批）
        assert build.instance_count == 391
        assert build.type_count == 27
        assert len(build.batches) == 27

    def test_m05_tree_batches(self, pygame_display) -> None:
        from pymc2.infrastructure.mission_pak import load_mission_pak, load_object_types

        mission = load_mission_pak(_ASSET_ROOT / "Data/Missions/mc2_m05.pak")
        types = load_object_types(_ASSET_ROOT / "Data/Objects/object2.pak")
        build = build_decoration_batches(_ASSET_ROOT, mission, types, (0, 0), 40, lambda x, y: 0.0)
        # m05 实测：窗 (0,0) 437 棵树 / 4 类型（建筑群 tile 54+ 全在窗外——留痕）
        assert build.instance_count == 437
        assert build.type_count == 4
        assert len(build.batches) == 4
