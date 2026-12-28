"""官方型号数值直源解析（R13-B）：Data/Objects 型号档案 + compbas.csv 组件表。

官方直源结构（本机资产实证，R13 考证留痕）：
- 机甲 ``{Name}.csv``（如 werewolf.csv）：行键 ``BaseInternalStructure`` /
  ``BaseArmorPoints`` 后跟 10 列部位值（Head/LeftArm/RightArm/LeftTorso/
  RightTorso/CenterTorso/LeftLeg/RightLeg/RearLeftTorso/RearRightTorso——
  RearCenterTorso 列在表但 werewolf 行值空）；武器 Item 行
  ``ItemNMasterId,MasterID,X,Y,CompBas#,Name,Range,Heat,Weight,1HitDamage,...``
  （CompBas# = compbas.csv 行 ID）。
- 载具/步兵 ``{Name}.fit``（如 Infantry.fit/LRMCarrier.fit）：[Front]/[Left]/
  [Right]/[Rear]/[Turret] 部位段各 ``CurInternalStructure``/``MaxArmorPoints``；
  武器 ``uc MasterID = N``（= compbas 行 ID）。
- ``compbas.csv``：表头 ``Component Table,Type,Name,crit hits,Recycle,Heat,
  Weight,Damage,BR,RP,Range,...``——ID/Type/Name 前三列 + 表头名对齐取值；
  武器行 Type 以 ``Weapon`` 结尾（EnergyWeapon/BallisticWeapon/MissileWeapon）；
  Range 列为 short/medium/long 标签（数字行为废弃/缺列行，不消费）。

换算刻度（锚点钉死，防想当然漂移）：
- hull：官方生存池（Σ结构 + Σ最大装甲）× ``HULL_SCALE``——锚点 = werewolf.csv
  结构 3+5+5+7+7+10+7+7=51 + 装甲 9+8+8+9+9+11+9+9+2+2+4=80 → 131 官方 →
  PyMC2 100（R12 起始名册刻度）。
- damage：官方 compbas Damage × ``DAMAGE_SCALE``——锚点 = compbas PPC dmg 7
  → PyMC2 PLAYER_PPC 25（campaign_state.py R12-A）。
- range：标签映射 ``RANGE_BY_LABEL``——short=300（mc2_01_Pat1.abl 接触区间
  上限 300 直源——R7 口径）、medium=420（PPC 现役先例 W2/R12）、long=600
  （官方无数字直源，1.43×medium 语义近似，留痕想当然风险）。
- cooldown：官方 Recycle × ``COOLDOWN_SCALE``——锚点 = PPC 6.67s → 现役
  2.5s（R12 敌方节奏口径），下限 1.0s（MG/SSRM 快射档）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# ------------------------------------------------------------------ 换算刻度（锚点见模块 docstring）

HULL_SCALE = 100.0 / 131.0
DAMAGE_SCALE = 25.0 / 7.0
COOLDOWN_SCALE = 2.5 / 6.67
MIN_COOLDOWN_S = 1.0
RANGE_BY_LABEL: dict[str, float] = {"short": 300.0, "medium": 420.0, "long": 600.0}

COMPBAS_HEADER_PREFIX = "Component Table"
_STRUCTURE_KEY = "baseinternalstructure"  # 行键小写比对（cells[0].strip().lower()）
_ARMOR_KEY = "basearmorpoints"
_WEAPON_TYPES = ("EnergyWeapon", "BallisticWeapon", "MissileWeapon")
# 官方 fit CSVFile 简称 → Objects 档案名（mc2_01 实证：CSVFile=LRMC vs LRMCarrier.fit）
_NAME_ALIASES = {"lrmc": "lrmcarrier"}


@dataclass(frozen=True)
class WeaponSpec:
    """直源武器规格（PyMC2 刻度）：name/damage/range_px/cooldown_s。"""

    name: str
    damage: int
    range_px: float
    cooldown_s: float


@dataclass(frozen=True)
class OfficialUnitProfile:
    """官方型号档案（PyMC2 刻度换算后）：hull + 武器表（火力序）。"""

    hull: int
    weapons: tuple[WeaponSpec, ...]

    @property
    def primary_weapon(self) -> WeaponSpec | None:
        """主武器（damage 最大者——官方齐射口径下的威胁代表）。"""
        return max(self.weapons, key=lambda w: w.damage, default=None)


@dataclass(frozen=True)
class _CompbasWeapon:
    """compbas.csv 单组件行（官方尺度）：name/damage/recycle/range 标签。"""

    name: str
    weapon_type: str
    damage: float
    recycle_s: float
    range_label: str

    @property
    def is_weapon(self) -> bool:
        return self.weapon_type in _WEAPON_TYPES


def _as_float(value: str, default: float = 0.0) -> float:
    try:
        return float(value)
    except ValueError:
        return default


def parse_compbas(path: Path) -> dict[int, _CompbasWeapon]:
    """compbas.csv → {行 ID: 组件}（表头名对齐；坏行跳过——手工表列数不齐容错）。"""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    header: list[str] | None = None
    table: dict[int, _CompbasWeapon] = {}
    for line in lines:
        if header is None:
            if line.startswith(COMPBAS_HEADER_PREFIX):
                header = [cell.strip().lower() for cell in line.split(",")]
            continue
        cells = [cell.strip() for cell in line.split(",")]
        if len(cells) < 11 or not cells[0].isdigit():
            continue
        row = dict(zip(header, cells, strict=False))
        # 表头列名带注释后缀（Damage (if ammo = explosive dam)）——前缀匹配取值
        damage_value = next((v for k, v in row.items() if k.startswith("damage")), "")
        recycle_value = next((v for k, v in row.items() if k.startswith("recycle")), "")
        table[int(cells[0])] = _CompbasWeapon(
            name=row.get("name", ""),
            weapon_type=row.get("type", ""),
            damage=_as_float(damage_value),
            recycle_s=_as_float(recycle_value),
            range_label=row.get("range", "").strip().lower(),
        )
    return table


def _weapon_spec(component: _CompbasWeapon) -> WeaponSpec | None:
    """compbas 组件 → PyMC2 武器规格（换算刻度见模块 docstring）；非武器 → None。"""
    if not component.is_weapon:
        return None
    range_px = RANGE_BY_LABEL.get(component.range_label)
    if range_px is None:
        return None  # 数字/NA 射程行（废弃/缺列）不消费
    return WeaponSpec(
        name=component.name,
        damage=max(1, round(component.damage * DAMAGE_SCALE)),
        range_px=range_px,
        cooldown_s=max(MIN_COOLDOWN_S, component.recycle_s * COOLDOWN_SCALE),
    )


def _load_mech_csv(path: Path, compbas: dict[int, _CompbasWeapon]) -> OfficialUnitProfile | None:
    """机甲 csv → profile：结构/装甲行求和 + Item 行 CompBas# 武器直源。"""
    structure_total = 0.0
    armor_total = 0.0
    weapon_ids: list[int] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        cells = [cell.strip() for cell in line.split(",")]
        key = cells[0].strip().lower()
        if key == _STRUCTURE_KEY:
            structure_total += sum(_as_float(cell) for cell in cells[1:])
        elif key == _ARMOR_KEY:
            armor_total += sum(_as_float(cell) for cell in cells[1:])
        elif re.fullmatch(r"item\d+masterid", key) and len(cells) >= 6 and cells[4].isdigit():
            weapon_ids.append(int(cells[4]))
    if structure_total + armor_total <= 0.0:
        return None
    weapons = tuple(
        spec
        for comp_id in weapon_ids
        if (component := compbas.get(comp_id)) is not None and (spec := _weapon_spec(component)) is not None
    )
    return OfficialUnitProfile(hull=max(1, round((structure_total + armor_total) * HULL_SCALE)), weapons=weapons)


_VEHICLE_STRUCTURE_RE = re.compile(r"CurInternalStructure\s*=\s*([\d.]+)", re.IGNORECASE)
_VEHICLE_ARMOR_RE = re.compile(r"MaxArmorPoints\s*=\s*([\d.]+)", re.IGNORECASE)
_VEHICLE_MASTER_RE = re.compile(r"uc\s+MasterID\s*=\s*(\d+)", re.IGNORECASE)


def _load_vehicle_fit(path: Path, compbas: dict[int, _CompbasWeapon]) -> OfficialUnitProfile | None:
    """载具/步兵 fit → profile：部位段结构+装甲求和 + MasterID 武器直源。"""
    text = path.read_text(encoding="utf-8", errors="replace")
    structure_total = sum(float(v) for v in _VEHICLE_STRUCTURE_RE.findall(text))
    armor_total = sum(float(v) for v in _VEHICLE_ARMOR_RE.findall(text))
    if structure_total + armor_total <= 0.0:
        return None
    weapon_ids = [int(v) for v in _VEHICLE_MASTER_RE.findall(text)]
    weapons = tuple(
        spec
        for comp_id in weapon_ids
        if (component := compbas.get(comp_id)) is not None and (spec := _weapon_spec(component)) is not None
    )
    return OfficialUnitProfile(hull=max(1, round((structure_total + armor_total) * HULL_SCALE)), weapons=weapons)


def load_official_unit_profile(
    name: str, objects_dir: Path, compbas: dict[int, _CompbasWeapon] | None = None
) -> OfficialUnitProfile | None:
    """官方型号名 → profile（csv 机甲 / fit 载具双形态；大小写不敏感；缺件 → None）。"""
    stem = _NAME_ALIASES.get(name.strip().lower(), name.strip().lower())
    table = compbas if compbas is not None else parse_compbas(objects_dir / "compbas.csv")
    for suffix in (".csv", ".fit", ".FIT"):
        candidate = objects_dir / f"{stem}{suffix}"
        if candidate.exists():
            return _load_mech_csv(candidate, table) if suffix == ".csv" else _load_vehicle_fit(candidate, table)
    return None
