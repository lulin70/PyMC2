"""W4 存档模型单测：战斗全量快照 roundtrip + RNG 序列连续性 + 旧档兼容。"""

from __future__ import annotations

import json
import random

import pytest

from pymc2.domain.elevation import ElevationGrid, generate_hills
from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, Mech, Weapon, WeaponType
from pymc2.domain.entities.mech_chassis import MechLocation
from pymc2.domain.entities.pilot import Pilot
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.vehicle import Vehicle
from pymc2.domain.save_game import SCHEMA_VERSION, SaveGame, build_save, restore_battle
from pymc2.domain.systems.ballistic import Projectile
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import start_campaign


def _mech(mech_id: str = "px-01", faction: Faction = Faction.PLAYER) -> Mech:
    mech = Mech(
        mech_id,
        faction,
        5 * TILE_SIZE_PX + 16.0,
        6 * TILE_SIZE_PX + 16.0,
        weapon=Weapon("ppc", 25, 420.0, 2.0, wtype=WeaponType.ENERGY),
        pilot=Pilot("talon"),
    )
    mech.chassis.mount_weapon(Weapon("mlaser", 15, 380.0, 1.5, mounted_location=MechLocation.RA))
    return mech


def _populated_service(elevation: ElevationGrid | None = None) -> BattleService:
    service = BattleService(rng=random.Random(7), elevation=elevation)
    mech = _mech()
    mech.heat.restore(33.0, 1.5)
    mech.move_target = (200.0, 180.0)
    mech.attack_target_id = "ex-01"
    mech.heading = 3
    mech.weapon.cd_remaining = 0.7
    service.add_mech(mech)
    service.add_mech(_mech("ex-01", Faction.ENEMY))
    service.add_mech(Vehicle("vh-01", Faction.ENEMY, 100.0, 100.0))
    service.add_mech(Turret("tu-01", Faction.ENEMY, 300.0, 300.0))
    service.projectiles = [Projectile("px-01", "ex-01", 10.0, 20.0, 30.0, 40.0, 25, True, speed_px_s=500.0)]
    service.selected_ids = ["px-01"]
    return service


class TestRoundtrip:
    def test_full_state_roundtrip(self) -> None:
        """单位动态字段/弹丸/选中/弹速逐字段相等（FR-3.2）。"""
        service = _populated_service(generate_hills())
        save = build_save(service, start_campaign(), service._rng)
        assert json.dumps(save.to_dict())  # JSON 可序列化
        restored = restore_battle(save, random.Random())
        assert set(restored.mechs) == set(service.mechs)
        for uid, original in service.mechs.items():
            copy = restored.mechs[uid]
            assert (copy.x, copy.y) == (original.x, original.y)
            assert copy.alive == original.alive
            if isinstance(copy, Mech):
                assert copy.heat.heat == original.heat.heat
                assert copy.heat.shutdown_remaining == original.heat.shutdown_remaining
                assert copy.move_target == original.move_target
                assert copy.fire_mode == original.fire_mode
                assert copy.guarding == original.guarding
                assert copy.attack_target_id == original.attack_target_id
                assert copy.heading == original.heading
                assert copy.weapon.cd_remaining == original.weapon.cd_remaining
                assert copy.weapon.wtype is WeaponType.ENERGY
                assert len(copy.weapons) == len(original.weapons)
                assert [w.cd_remaining for w in copy.weapons] == [w.cd_remaining for w in original.weapons]
            else:
                assert copy.hp == original.hp
        assert len(restored.projectiles) == 1
        p0, p1 = restored.projectiles[0], service.projectiles[0]
        assert (p0.attacker_id, p0.target_id, p0.x, p0.y, p0.will_hit, p0.speed_px_s) == (
            p1.attacker_id,
            p1.target_id,
            p1.x,
            p1.y,
            p1.will_hit,
            p1.speed_px_s,
        )
        assert restored.selected_ids == ["px-01"]
        assert restored.elevation.rows == service.elevation.rows
        assert restored.projectile_speed_px_s == service.projectile_speed_px_s

    def test_rng_sequence_continuity(self) -> None:
        """读档后 setstate → 随机序列与存档点完全一致（tester 评审项）。"""
        service = _populated_service()
        rng = service._rng
        save = build_save(service, start_campaign(), rng)
        seq_expected = [rng.random() for _ in range(5)]
        restored_rng = random.Random()
        restore_battle(save, restored_rng)
        seq_restored = [restored_rng.random() for _ in range(5)]
        assert seq_restored == seq_expected

    def test_schema_version_pin(self) -> None:
        assert SCHEMA_VERSION == 1

    def test_corrupt_inputs_raise_valueerror(self) -> None:
        """损坏/版本不符 → ValueError/KeyError（SaveService 层转枚举码）。"""
        with pytest.raises(ValueError):
            SaveGame.from_dict({"version": 99})
        with pytest.raises(KeyError):
            SaveGame.from_dict({"version": 1})

    def test_legacy_save_missing_dynamic_fields(self) -> None:
        """旧档兼容：缺动态字段 → 出厂值恢复不抛异常。"""
        service = _populated_service()
        save = build_save(service, start_campaign(), service._rng)
        data = save.to_dict()
        for unit in data["battle"]["units"]:
            unit.pop("heat", None)
            unit.pop("move_target", None)
            unit.pop("weapon_cd", None)
        restored = restore_battle(SaveGame.from_dict(data), random.Random())
        mech = restored.mechs["px-01"]
        assert mech.heat.heat == 0.0
        assert mech.move_target is None
        assert mech.weapon.cd_remaining == 0.0
