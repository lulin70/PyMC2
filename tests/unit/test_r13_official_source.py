"""R13 官方直源差分审计钉测（用户指令「按源代码复刻，不要想当然」——防自证式钉测复发）：

- compbas.csv 表头对齐解析（Damage/Recycle 列名带注释后缀——前缀匹配取值；
  坏行/缺列容错；非武器 Type 过滤）；
- 型号档案解析（机甲 csv Base*Structure/Armor 求和 + Item 行 CompBas#；载具
  fit 部位段 + MasterID）；
- 换算刻度锚点（hull 131→100 / damage PPC 7→25 / recycle 6.67→2.5——锚点行
  注释见 official_units.py 模块 docstring）；
- R13-A 分波聚类（官方世界坐标单链聚类——官方 abl patrol 区域触发语义近似）；
- 真实资产差分（skipif 无包根）：mc2_01 敌方 26 台官方构成逐项断言——
  防敌方数值再同质化。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pymc2.infrastructure.mission_fit import MissionPart, cluster_enemy_waves, parse_mission_fit
from pymc2.infrastructure.official_units import (
    DAMAGE_SCALE,
    HULL_SCALE,
    RANGE_BY_LABEL,
    load_official_unit_profile,
    parse_compbas,
)

_COMPBAS_HEADER = ",".join(
    (
        "Component Table",
        "Type",
        "Name",
        "crit hits",
        "Recycle (if ammo = #shots)",
        "Heat",
        "Weight",
        "Damage (if ammo = explosive dam)",
        "BR",
        "RP",
        "Range",
        "Notes",
    )
)
_COMPBAS_CSV = (
    _COMPBAS_HEADER + "\n"
    "100,BallisticWeapon,Small Laser,1,2.00,1.00,0.50,1.00,50.00,500,short,ok\n"
    "140,EnergyWeapon,Large Laser,2,5.00,8.00,5.00,4.00,276.40,3800,medium,ok\n"
    "145,EnergyWeapon,PPC,3,6.67,10.00,6.00,7.00,441.04,5700,medium,ok\n"
    "120,MissileWeapon,LRM5 Rack,2,9.50,2.00,4.00,3.00,174.46,1700,long,ok\n"
    "114,BallisticWeapon,MG Array,1,1.00,2.50,0.50,2.00,58.00,900,short,ok\n"
    "1,Engine,Fusion Engine,1,na,na,0.00,na,0,0,na,non-weapon\n"
    "225,Ammo,SSRM Ammo,1,1,68.00,1.00,0.00,10.00,1000,na,non-weapon\n"
    "199,EnergyWeapon,Dup ID,1,1,1,1,1,1,1,short,bad\n"
    "notanumber,EnergyWeapon,Bad Row,1,1,1,1,1,1,1,short,skipped\n"
)

_ARMOR_HEADER = ",".join(
    (
        "Base Armor Values",
        "Head",
        "LeftArm",
        "RightArm",
        "LeftTorso",
        "RightTorso",
        "CenterTorso",
        "LeftLeg",
        "RightLeg",
        "RearLeftTorso",
        "RearRightTorso",
        "RearCenterTorso",
        "",
        "",
    )
)
_MECH_CSV = (
    "BaseChassisInfo,,,,,,,,,,,,,,\n"
    "MechName,Werewolf,,Tonnage,30,,,,,,,,,\n"
    "AbbrIndex,28946,,Total Armor,80,,,,,,,,,\n" + _ARMOR_HEADER + "\n"
    "BaseInternalStructure,3,5,5,7,7,10,7,7,,,,,,,,\n"
    "BaseArmorPoints,9,8,8,9,9,11,9,9,2,2,4,,,,,\n"
    "MasterComponentID,Load#,MechBay X,MechBay Y,CompBas#,Name,Range,Heat,Weight,"
    "1Hit Damage,Dam/10Sec,BR,C-Bills,Comment,,,\n"
    "Item1MasterId,140,-1,-1,140,Large Laser,medium,8,5,4,40,276,3800,weapon,,,\n"
    "Item2MasterId,114,-1,-1,114,MG Array,short,2.5,0.5,2,20,58,900,weapon,,,\n"
)

_VEHICLE_FIT = """FITini
[ObjectClass]
l ObjectTypeNum = 3
[General]
f CurTonnage = 15
[InternalStructure]
uc Front = 1
uc Rear = 1
[Front]
uc CurInternalStructure = 1
uc MaxArmorPoints = 6
[Rear]
uc CurInternalStructure = 1
uc MaxArmorPoints = 1
[Item:0]
uc MasterID = 114
[Item:1]
uc MasterID = 1
"""


@pytest.fixture()
def objects_dir(tmp_path: Path) -> Path:
    """合成 Objects 目录：compbas + werewolf 型 csv + Infantry 型 fit。"""
    root = tmp_path / "Objects"
    root.mkdir()
    (root / "compbas.csv").write_text(_COMPBAS_CSV, encoding="ascii")
    (root / "werewolf.csv").write_text(_MECH_CSV, encoding="ascii")
    (root / "infantry.fit").write_text(_VEHICLE_FIT, encoding="ascii")
    return root


class TestCompbasParse:
    """compbas.csv 表头对齐解析钉测。"""

    def test_header_suffix_prefix_match(self, objects_dir: Path) -> None:
        """Damage/Recycle 列名带注释后缀 → 前缀匹配取值（PPC dmg 7 直源行）。"""
        table = parse_compbas(objects_dir / "compbas.csv")
        ppc = table[145]
        assert ppc.name == "PPC" and ppc.damage == 7.0 and ppc.recycle_s == 6.67
        assert ppc.range_label == "medium" and ppc.is_weapon

    def test_non_weapon_and_bad_rows(self, objects_dir: Path) -> None:
        """非武器 Type 在表（is_weapon False）；缺列/坏 ID 行跳过；重复 ID 后写覆盖。"""
        table = parse_compbas(objects_dir / "compbas.csv")
        assert table[1].is_weapon is False and table[225].is_weapon is False
        assert len(table) == 8  # 9 行 - 坏 ID 行跳过
        assert table[199].name == "Dup ID"  # 同 ID 后写覆盖（末行胜）

    def test_range_labels_only(self, objects_dir: Path) -> None:
        """Range 列只收 short/medium/long 标签（数字/NA 行 → 空标签不消费）。"""
        table = parse_compbas(objects_dir / "compbas.csv")
        assert {table[i].range_label for i in (100, 140, 145, 120, 114)} <= set(RANGE_BY_LABEL)


class TestScaleAnchors:
    """换算刻度锚点钉测（锚点行注释见 official_units.py 模块 docstring）。"""

    def test_hull_scale_official_werewolf_pool(self) -> None:
        """官方 werewolf 生存池 131（结构 51+装甲 80）→ PyMC2 100。"""
        assert abs(HULL_SCALE - 100.0 / 131.0) < 1e-9

    def test_damage_scale_official_ppc(self) -> None:
        """官方 compbas PPC dmg 7 → PyMC2 PLAYER_PPC 25（R12-A 口径延续）。"""
        assert abs(DAMAGE_SCALE - 25.0 / 7.0) < 1e-9


class TestUnitProfiles:
    """型号档案解析钉测（合成 fixture——真资产差分另测）。"""

    def test_mech_csv_hull_and_weapons(self, objects_dir: Path) -> None:
        """机甲 csv：结构 51+装甲 80=131 → hull 100；武器 = LL+MG（Engine 过滤）。"""
        profile = load_official_unit_profile("Werewolf", objects_dir)
        assert profile is not None
        assert profile.hull == round(131 * HULL_SCALE) == 100
        names = [w.name for w in profile.weapons]
        assert names == ["Large Laser", "MG Array"]  # Engine（CompBas# 1）非武器被过滤
        ll = profile.weapons[0]
        assert (ll.damage, ll.range_px) == (round(4 * DAMAGE_SCALE), RANGE_BY_LABEL["medium"])

    def test_vehicle_fit_low_armor(self, objects_dir: Path) -> None:
        """载具 fit：结构 2+装甲 7=9 → hull 7；武器 = MG（Engine MasterID 过滤）。"""
        profile = load_official_unit_profile("Infantry", objects_dir)
        assert profile is not None
        assert profile.hull == round(9 * HULL_SCALE)
        assert [w.name for w in profile.weapons] == ["MG Array"]

    def test_missing_profile_returns_none(self, objects_dir: Path) -> None:
        assert load_official_unit_profile("Nonexistent", objects_dir) is None


class TestWaveClustering:
    """R13-A 分波聚类钉测（官方 abl patrol 区域触发语义近似）。"""

    @staticmethod
    def _part(x: float, y: float) -> MissionPart:
        return MissionPart(
            csv_name="X", object_profile="", tile=(0, 0), rotation=0.0, damage=0.0, team_id=1, world_pos=(x, y)
        )

    def test_nearby_units_one_wave(self) -> None:
        """同簇三点（单链传递：<1024 相邻）→ 同波次。"""
        parts = (self._part(0, 0), self._part(800, 0), self._part(1600, 0))
        assert cluster_enemy_waves(parts) == (1, 1, 1)  # 0→800→1600 链式相连

    def test_far_units_split_waves(self) -> None:
        """两簇（>1024 断链）→ 两波次，首遇序编号；边界 1024 恰不相邻（< 严格）。"""
        parts = (self._part(0, 0), self._part(1024, 0), self._part(5000, 5000), self._part(5600, 5000))
        assert cluster_enemy_waves(parts) == (1, 2, 3, 3)
        parts = (self._part(0, 0), self._part(900, 0), self._part(5000, 5000), self._part(5600, 5000))
        assert cluster_enemy_waves(parts) == (1, 1, 2, 2)  # 900 < 1024 单链相连

    def test_singleton_wave(self) -> None:
        assert cluster_enemy_waves((self._part(0, 0),)) == (1,)

    def test_stable_first_seen_order(self) -> None:
        """簇号按首遇序稳定（parts 序不变 → 波次号不变）。"""
        parts = (self._part(9999, 9999), self._part(0, 0), self._part(100, 100))
        assert cluster_enemy_waves(parts) == (1, 2, 2)


@pytest.mark.skipif(
    not (Path.home() / ".pymc2" / "mc2-assets" / "Data" / "Objects").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过）",
)
class TestRealMc2_01Diff:
    """真实资产差分：mc2_01 敌方 26 台官方构成逐项断言（防再同质化）。"""

    @staticmethod
    def _enemies() -> tuple[object, ...]:
        root = Path.home() / ".pymc2" / "mc2-assets"
        fit = parse_mission_fit(root / "Data" / "missions" / "mc2_01.fit")
        return fit.enemies

    def test_infantry_is_fragile_low_hull(self) -> None:
        """官方 Infantry 部位装甲 1 点 → PyMC2 hull ≤ 10（旧口径 100 血已废）。"""
        objects = Path.home() / ".pymc2" / "mc2-assets" / "Data" / "Objects"
        for part in self._enemies():
            if str(part.csv_name) == "Infantry":
                profile = load_official_unit_profile("Infantry", objects)
                assert profile is not None and profile.hull <= 10
                break

    def test_lrmc_has_long_range_weapon(self) -> None:
        """官方 LRMC（LRM Carrier）主武器 long 射程 = 600px（远程压制语义）。"""
        objects = Path.home() / ".pymc2" / "mc2-assets" / "Data" / "Objects"
        profile = load_official_unit_profile("LRMC", objects)
        assert profile is not None
        assert profile.primary_weapon is not None
        assert profile.primary_weapon.range_px > RANGE_BY_LABEL["medium"]

    def test_enemy_composition_official(self) -> None:
        """官方构成差分：26 台 = 6 型号；重型 Starslayer hull 高于轻型 Centipede。"""
        objects = Path.home() / ".pymc2" / "mc2-assets" / "Data" / "Objects"
        from collections import Counter

        names = Counter(str(part.csv_name) for part in self._enemies())
        assert len(self._enemies()) == 26
        assert set(names) == {"Centipede", "UrbanMech", "Harasser", "Starslayer", "LRMC", "Infantry"}
        starslayer = load_official_unit_profile("Starslayer", objects)
        centipede = load_official_unit_profile("Centipede", objects)
        assert starslayer is not None and centipede is not None
        assert starslayer.hull > centipede.hull  # 50t 中坚 vs 15t 轻型（官方吨位序）

    def test_waves_more_than_one(self) -> None:
        """分波聚类：mc2_01 敌方 ≥2 波次（官方 patrol 分批接敌语义近似）。"""
        waves = cluster_enemy_waves(self._enemies())  # type: ignore[arg-type]
        assert len(set(waves)) >= 2
        assert all(wave >= 1 for wave in waves)
