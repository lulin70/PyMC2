"""T5-3 场景静态对象合批单测（docs/TRUE3D_DESIGN_20261209.md §8/T5-3）。

纯逻辑钉（CI 可跑）：Windows 反斜杠 BITMAP basename、合批裁剪窗/贴地/索引
偏移（monkeypatch 类型烘焙——不依赖真资产）。真资产钉（本地取证）：
TC1_1.ase 烘焙 + m05 树批计数。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygame
import pytest

from pymc2.infrastructure.mission_pak import MissionTerrain, ObjectTypeDef, TerrainGrid, TerrainTile
from pymc2.presentation.decor3d import DecorationBuild, _texture_surface_for_ase, build_decoration_batches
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
    """双三角最小网格（per_instance 顶点数 6——合批偏移断言用）。"""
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
    """ASE ``*BITMAP`` Windows 反斜杠路径 basename 钉（POSIX Path.name 不切 '\\'——实测坑）。"""

    def test_windows_path_basename(self, tmp_path: Path, pygame_display) -> None:
        ase = tmp_path / "tree1.ase"
        ase.write_text('*MAP_DIFFUSE { *BITMAP "\\\\aas1\\mc2\\Art\\MC2_Trees\\A_TreeClump1.tga" }', encoding="ascii")
        tex_dir = tmp_path / "128"
        tex_dir.mkdir()
        surface = pygame.Surface((16, 16), pygame.SRCALPHA)
        pygame.image.save(surface, str(tex_dir / "A_TreeClump1.tga"))
        loaded = _texture_surface_for_ase(ase, tmp_path)
        assert loaded is not None
        assert loaded.get_size() == (16, 16)

    def test_missing_texture_returns_none(self, tmp_path: Path, pygame_display) -> None:
        ase = tmp_path / "tree1.ase"
        ase.write_text('*MAP_DIFFUSE { *BITMAP "\\\\srv\\gone.tga" }', encoding="ascii")
        (tmp_path / "128").mkdir()
        assert _texture_surface_for_ase(ase, tmp_path) is None


class TestBuildBatches:
    """合批纯逻辑钉：裁剪窗过滤 + 贴地 z + 实例平移 + 索引偏移（monkeypatch 烘焙）。"""

    @pytest.fixture()
    def baked_type(self, monkeypatch: pytest.MonkeyPatch, pygame_display) -> ObjectTypeDef:
        definition = ObjectTypeDef(type_index=42, object_class=0, name="tc1_1", appearance_name="tc1_1")
        monkeypatch.setattr(
            "pymc2.presentation.decor3d._bake_type", lambda root, d: (_mesh_2tri(), pygame.Surface((4, 4)))
        )
        return definition

    def test_crop_filter_and_grounding(self, tmp_path: Path, baked_type: ObjectTypeDef) -> None:
        from pymc2.infrastructure.mission_pak import ObjPlacement

        terrain = _terrain()
        # half = 9×128/2 = 576 wu。窗 (0,0) 40 tile = 1280px > 全图（8 tile = 256px）
        # → 全部在窗内。z lookup 返回常量 7.0 → 每实例贴地 z。
        placements = (ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0), ObjPlacement(42, 128.0, -128.0, 0.0, 0.0, 0, 0, 0))
        mission = MissionTerrain(terrain=terrain.terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {42: baked_type}, (0, 0), 40, lambda x, y: 7.0)
        assert isinstance(build, DecorationBuild)
        assert build.instance_count == 2
        assert build.type_count == 1
        assert len(build.batches) == 1
        batch = build.batches[0]
        assert len(batch.positions) == 12  # 2 实例 × 6 顶点
        # 实例 1：x=0 wu → (0+576)×0.25 = 144px；y=0 → (576−0)×0.25 = 144px
        assert batch.positions[0, 0] == pytest.approx(144.0)
        assert batch.positions[0, 1] == pytest.approx(144.0)
        assert batch.positions[0, 2] == pytest.approx(7.0)
        # 实例 2：x=128 wu → (704)×0.25 = 176px；y=−128 → (704)×0.25 = 176px
        assert batch.positions[6, 0] == pytest.approx(176.0)
        assert batch.positions[6, 1] == pytest.approx(176.0)

    def test_out_of_window_culled(self, tmp_path: Path, baked_type: ObjectTypeDef) -> None:
        from pymc2.infrastructure.mission_pak import ObjPlacement

        terrain = _terrain()
        placements = (
            ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),  # tile (0,0) 窗内
            ObjPlacement(42, 4992.0, 4992.0, 0.0, 0.0, 0, 0, 0),  # x → (5568)×.25=1392 > 1280 窗外
        )
        mission = MissionTerrain(terrain=terrain.terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {42: baked_type}, (0, 0), 40, lambda x, y: 0.0)
        assert build.instance_count == 1

    def test_non_tree_class_skipped(self, tmp_path: Path, pygame_display) -> None:
        from pymc2.infrastructure.mission_pak import ObjPlacement

        building = ObjectTypeDef(type_index=357, object_class=1, name="b", appearance_name="b")
        placements = (ObjPlacement(357, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),)
        mission = MissionTerrain(terrain=_terrain().terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {357: building}, (0, 0), 40, lambda x, y: 0.0)
        assert build.instance_count == 0
        assert build.batches == ()

    def test_index_offsets_per_instance(self, tmp_path: Path, baked_type: ObjectTypeDef) -> None:
        from pymc2.infrastructure.mission_pak import ObjPlacement

        placements = (
            ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),
            ObjPlacement(42, 128.0, 128.0, 0.0, 0.0, 0, 0, 0),
        )
        mission = MissionTerrain(terrain=_terrain().terrain, objects=placements)
        build = build_decoration_batches(tmp_path, mission, {42: baked_type}, (0, 0), 40, lambda x, y: 0.0)
        indices = build.batches[0].indices
        assert indices[:6].tolist() == [0, 1, 2, 3, 4, 5]
        assert indices[6:].tolist() == [6, 7, 8, 9, 10, 11]  # 实例 2 = 实例 1 + per_vertex(6)


@_require_asset
class TestDecorRealAssets:
    """真资产钉：TC1_1.ase 烘焙链 + m05 树批（本地取证）。"""

    def test_tc1_1_bake(self, pygame_display) -> None:
        from pymc2.presentation.decor3d import _bake_type

        definition = ObjectTypeDef(type_index=531, object_class=0, name="tc1_1", appearance_name="tc1_1")
        baked = _bake_type(_ASSET_ROOT, definition)
        assert baked is not None
        mesh, texture = baked
        assert mesh.face_count == 15  # TC1_1.ase 实测 15 面（交叉 quad）
        assert texture.get_size() == (128, 128)  # A_TreeClump1.tga

    def test_m05_tree_batches(self, pygame_display) -> None:
        from pymc2.infrastructure.mission_pak import load_mission_pak, load_object_types

        mission = load_mission_pak(_ASSET_ROOT / "Data/Missions/mc2_m05.pak")
        types = load_object_types(_ASSET_ROOT / "Data/Objects/object2.pak")
        build = build_decoration_batches(_ASSET_ROOT, mission, types, (0, 0), 40, lambda x, y: 0.0)
        # m05 实测：裁剪窗 (0,0) 437 棵树 / 4 类型（tc1_1..4；全图 4161 棵）
        assert build.instance_count == 437
        assert build.type_count == 4
        assert len(build.batches) == 4
        for batch in build.batches:
            assert len(batch.positions) % 3 == 0  # 按面展开顶点（3 顶点/面）
