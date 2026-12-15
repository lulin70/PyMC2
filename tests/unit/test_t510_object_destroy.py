"""T5-10 静态对象摧毁态单测（docs/TRUE3D_DESIGN_20261209.md §8）。

官方链直源钉：Building::setDamage（bldng.cpp:1144-1153 damage ≥ level →
OBJECT_STATUS_DESTROYED → genDmgShape 换装）→ PyMC2 最小闭环 = 弹丸落点
命中 BattleObject → destroyed → decor3d destroyed_ids 分派 dmg mesh/影子。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygame
import pytest

from pymc2.domain.entities.mech import MechLocation
from pymc2.domain.systems.ballistic import Projectile
from pymc2.infrastructure.mission_pak import MissionTerrain, ObjectTypeDef, ObjPlacement, TerrainGrid, TerrainTile
from pymc2.presentation.decor3d import build_decoration_batches
from pymc2.presentation.mech3d import MechMesh3D
from pymc2.services.battle_service import BattleObject, BattleService
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

_ASSET_ROOT = Path.home() / ".pymc2/mc2-assets"
_require_asset = pytest.mark.skipif(
    not (_ASSET_ROOT / "Data/TGL/oak1.ase").exists(),
    reason="无真实 MC2 资产环境（CI 跳过；本地取证）",
)


def _mesh(size: int) -> MechMesh3D:
    """size 顶点最小网格（正常 6 / 毁坏 3 顶点区分批归属）。"""
    return MechMesh3D(
        positions=np.zeros((size, 3), dtype=np.float32),
        normals=np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (size, 1)),
        uvs=np.zeros((size, 2), dtype=np.float32),
        indices=np.array(list(range(size)), dtype=np.uint32),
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


def _projectile(x: float, y: float, damage: float) -> Projectile:
    """落点弹丸最小构造（attacker/target 字段为结算链上下文占位）。"""
    return Projectile(
        attacker_id="a",
        target_id="b",
        x=0.0,
        y=0.0,
        impact_x=x,
        impact_y=y,
        damage=damage,
        will_hit=False,
        location=MechLocation.CT,
        speed_px_s=480.0,
    )


class TestBattleObjectImpact:
    """弹丸落点 → BattleObject 命中/摧毁（Building::setDamage 语义）。"""

    def _service_with_object(self, x: float = 300.0, y: float = 100.0) -> BattleService:
        service = BattleService()
        service.add_object(BattleObject(index=7, x=x, y=y, hp=10.0, appearance="oak1", object_class=0))
        return service

    def test_impact_damages_object(self) -> None:
        service = self._service_with_object()
        service._resolve_object_impact(_projectile(300.0, 100.0, 4.0))
        obj = service.objects[7]
        assert obj.hp == pytest.approx(6.0)
        assert obj.destroyed is False

    def test_impact_destroys_object_and_fires_hook(self) -> None:
        service = self._service_with_object()
        events: list[tuple[str, dict]] = []
        service.combat_hook = lambda kind, payload: events.append((kind, payload))
        service._resolve_object_impact(_projectile(304.0, 104.0, 12.0))  # 域内（≤8px）
        assert service.objects[7].destroyed is True
        assert [kind for kind, _payload in events] == ["object_destroyed"]
        assert events[0][1]["index"] == 7
        assert events[0][1]["appearance"] == "oak1"

    def test_scatter_miss_outside_radius(self) -> None:
        service = self._service_with_object()
        service._resolve_object_impact(_projectile(320.0, 100.0, 12.0))  # 20px > 半径 8
        obj = service.objects[7]
        assert obj.hp == pytest.approx(10.0)
        assert obj.destroyed is False

    def test_destroyed_object_not_rehit(self) -> None:
        service = self._service_with_object()
        service.objects[7].destroyed = True
        service._resolve_object_impact(_projectile(300.0, 100.0, 5.0))
        assert service.objects[7].hp == pytest.approx(10.0)  # 摧毁态不再受击


class TestBuilderObjectInjection:
    """builder 窗内树/建筑 → BattleObject（index = ObjPlacement 枚举序）。"""

    def test_typed_window_objects_injected(self, tmp_path: Path) -> None:
        from tests.unit.test_mission_pak_builder import _MissionDirs, _side_elevations, _tile_world

        mission_dirs = _MissionDirs(tmp_path, [(11, (0, "oak1"))])
        pak = mission_dirs.write_mission(
            "m",
            _side_elevations(60),
            [(1, 45, *_tile_world(30, 30), 0.0, 0, True, True)],
            objects=[(11, *_tile_world(32, 30), 100.0, 0.0, 0, -1, -1)],
        )
        result = build_battle_from_mission_pak(pak, mission_dirs.missions / "m.fit", mission_dirs.object_types_path)
        objects = result.service.objects
        assert len(objects) == 1
        obj = objects[0]
        assert obj.index == 0
        assert obj.appearance == "oak1"
        assert obj.object_class == 0
        assert obj.destroyed is False
        assert obj.x == pytest.approx(32 * 32 + 16)  # tile 中心粒度（同 unit 口径）


class TestDamageDispatch:
    """decor3d destroyed_ids 分派：dmg mesh 批/影子 + 缺资产回退（monkeypatch）。"""

    def _baked_scene(self, monkeypatch: pytest.MonkeyPatch) -> ObjectTypeDef:
        definition = ObjectTypeDef(type_index=42, object_class=0, name="oak1", appearance_name="oak1")
        monkeypatch.setattr(
            "pymc2.presentation.decor3d._bake_variants",
            lambda tgl_dir, d: ((_mesh(3 if d.appearance_name == "stumproots" else 6), pygame.Surface((4, 4))),),
        )
        monkeypatch.setattr(
            "pymc2.presentation.decor3d._damage_assets",
            lambda tgl_dir, d: (((_mesh(3), pygame.Surface((4, 4))),), (_mesh(3), pygame.Surface((4, 4)))),
        )
        return definition

    def test_destroyed_instance_dispatches_damage_mesh(
        self, tmp_path: Path, pygame_display, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        definition = self._baked_scene(monkeypatch)
        placements = (ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0), ObjPlacement(42, 128.0, 0.0, 0.0, 0.0, 0, 0, 0))
        mission = MissionTerrain(
            terrain=TerrainGrid(9, tuple(tuple(TerrainTile(0.0, None, None) for _ in range(8)) for _ in range(8))),
            objects=placements,
        )
        build = build_decoration_batches(
            tmp_path, mission, {42: definition}, (0, 0), 40, lambda x, y: 0.0, destroyed_ids=frozenset({0})
        )
        assert build.instance_count == 2
        sizes = sorted(len(batch.positions) for batch in build.batches)
        assert sizes == [3, 6]  # 实例 0 = 毁坏 3 顶点批；实例 1 = 正常 6 顶点批

    def test_damage_assets_missing_falls_back(
        self, tmp_path: Path, pygame_display, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        definition = ObjectTypeDef(type_index=42, object_class=0, name="oak1", appearance_name="oak1")
        monkeypatch.setattr(
            "pymc2.presentation.decor3d._bake_variants",
            lambda tgl_dir, d: ((_mesh(6), pygame.Surface((4, 4))),),
        )
        monkeypatch.setattr("pymc2.presentation.decor3d._damage_assets", lambda tgl_dir, d: None)
        placements = (ObjPlacement(42, 0.0, 0.0, 0.0, 0.0, 0, 0, 0),)
        mission = MissionTerrain(
            terrain=TerrainGrid(9, tuple(tuple(TerrainTile(0.0, None, None) for _ in range(8)) for _ in range(8))),
            objects=placements,
        )
        build = build_decoration_batches(
            tmp_path, mission, {42: definition}, (0, 0), 40, lambda x, y: 0.0, destroyed_ids=frozenset({0})
        )
        assert len(build.batches) == 1
        assert len(build.batches[0].positions) == 6  # 官方 GetNumShapes()==0 → 保持正常 shape


@pytest.mark.skipif(not (_ASSET_ROOT / "Data/TGL/oak1.ini").exists(), reason="无真实 MC2 资产环境")
class TestDamageAssetsReal:
    """真资产毁坏链钉：oak1.ini [TGLDamage] stumproots/stumprootsX（本地取证）。"""

    def test_oak1_damage_chain(self, pygame_display) -> None:
        from pymc2.presentation.decor3d import _damage_assets

        definition = ObjectTypeDef(type_index=0, object_class=0, name="oak1", appearance_name="oak1")
        assets = _damage_assets(_ASSET_ROOT / "Data" / "TGL", definition)
        assert assets is not None
        variants, shadow = assets
        assert variants is not None and len(variants) >= 1  # stumproots.ase 毁坏网格
        assert shadow is not None  # stumprootsX.ase 毁坏态影子
