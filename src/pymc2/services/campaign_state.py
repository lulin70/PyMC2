"""战役状态（M5）：RP 账本 + 名册 + 任务指针，含 Pilot/底盘/机甲三档序列化。

MC2 参照：logistics 层的战役持久状态（RP 点数、mech 名册、任务进度）。本波最小实现：
- CampaignState：campaign_id / mission_index / requisition_points / roster（整备层 Mech 对象）。
- Pilot 序列化在 domain/entities/pilot.py（to_dict/from_dict，M4 遗留项补齐）。
- 底盘序列化只携带各部位 armor/structure 余量（任务间携带的核心口径）；武器槽随名册
  入档（D8 多武器槽：slots 键，旧档缺键默认主武器——W8 先例）；热量为战斗内临时
  状态，不入档（新任务由 Mech 构造重新挂载/归零）。
- max_hull 单独入档：受损底盘的 total_integrity 已低于出厂值，重建时必须恢复
  hull_ratio 的分母口径（AI PRESERVE_FORCE 判定依赖）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pymc2.domain.entities.mech import Faction, FireMode, Mech, Weapon, WeaponType
from pymc2.domain.entities.mech_chassis import BodyPart, MechChassis, MechLocation
from pymc2.domain.entities.pilot import Pilot
from pymc2.domain.entities.turret import TURRET_DEFAULT_HP, Turret
from pymc2.domain.entities.unit import Unit
from pymc2.domain.entities.vehicle import VEHICLE_DEFAULT_HP, Vehicle

CAMPAIGN_ID_DEMO = "demo"
STARTING_REQUISITION_POINTS = 30
STARTING_ROSTER_HULL = 100

# 2.32 战役口径（W9_DESIGN §1 M4）：原版货币命名对齐——展示层（面板槽位/结算/
# 简报三处）单点引用本常量；存储键保持 requisition_points（旧档零迁移）。
C_BILLS = "C-Bills"

# 起始名册武器（口径与 create_m2_battle 双机甲一致）。
PLAYER_PPC = ("ppc", 25, 420.0, 2.0)
PLAYER_MLASER = ("mlaser", 15, 380.0, 1.5)
# R12-A 官方编制直源（mc2_01.fit PlayerPart×3 + compbas.csv 武器表——用户裁决
# 「战役始终失败」平衡修复）：Werewolf = Large Laser、Bushwacker = PPC/AC10。
# 数值刻度 = PyMC2 现役（PPC 25 基准 × 官方 dmg 比例 4/7、6/7——compbas 列序
# name/reload/heat/?/damage；冷却保持现役节奏口径留痕）。
PLAYER_LLASER = ("llaser", 14, 420.0, 1.8)
PLAYER_AC10 = ("ac10", 21, 400.0, 2.5)


# ------------------------------------------------------------------ 底盘 / 机甲序列化


def chassis_to_dict(chassis: MechChassis) -> dict[str, Any]:
    """底盘快照：八部位 armor/structure 余量（部位键用枚举 value，JSON 友好）。"""
    return {
        "parts": {
            location.value: {"armor": part.armor, "structure": part.structure}
            for location, part in chassis.parts.items()
        }
    }


def chassis_from_dict(data: dict[str, Any]) -> MechChassis:
    """从快照重建底盘（武器槽为空，由 mech_from_dict 重新挂载）。"""
    parts = {
        MechLocation(key): BodyPart(armor=float(part["armor"]), structure=float(part["structure"]))
        for key, part in dict(data["parts"]).items()
    }
    missing = [location.value for location in MechLocation if location not in parts]
    if missing:
        raise ValueError(f"chassis snapshot missing locations: {', '.join(missing)}")
    return MechChassis(parts)


def weapon_to_dict(weapon: Weapon) -> dict[str, Any]:
    """武器静态参数快照（W4 增补 wtype；冷却余量由战斗快照单独携带）。"""
    return {
        "name": weapon.name,
        "damage": weapon.damage,
        "range_px": weapon.range_px,
        "cooldown_s": weapon.cooldown_s,
        "mounted_location": weapon.mounted_location.value,
        "heat_per_shot": weapon.heat_per_shot,
        "wtype": weapon.wtype.value,
    }


def weapon_from_dict(data: dict[str, Any]) -> Weapon:
    """从快照重建武器（挂载部位缺省 CT；wtype 缺省 BALLISTIC 兼容旧档）。"""
    return Weapon(
        name=str(data["name"]),
        damage=int(data["damage"]),
        range_px=float(data["range_px"]),
        cooldown_s=float(data["cooldown_s"]),
        mounted_location=MechLocation(str(data.get("mounted_location", MechLocation.CT.value))),
        heat_per_shot=float(data.get("heat_per_shot", 5.0)),
        wtype=WeaponType(str(data.get("wtype", WeaponType.BALLISTIC.value))),
    )


def mech_to_dict(mech: Mech) -> dict[str, Any]:
    """机甲整备快照：标识/位置/武器/底盘余量/驾驶员/max_hull（M5 名册入档单元）。

    D8 多武器槽：slots 逐武器入档（副武器跨任务携带）；单武器机甲恒主武器一槽。
    """
    return {
        "id": mech.id,
        "faction": mech.faction.value,
        "x": mech.x,
        "y": mech.y,
        "max_hull": mech.max_hull,
        "weapon": weapon_to_dict(mech.weapon),
        "chassis": chassis_to_dict(mech.chassis),
        "pilot": mech.pilot.to_dict() if mech.pilot is not None else None,
        "slots": {
            location.value: [weapon_to_dict(weapon) for weapon in mech.chassis.slots[location]]
            for location in MechLocation
            if mech.chassis.slots[location]
        },
    }


def _mount_slots_from_snapshot(mech: Mech, slots_data: dict[str, Any]) -> None:
    """多武器槽快照 → 清空重挂（W2 多槽口径；entry 可含 cd 战斗余量，缺省 0）。"""
    for location in MechLocation:
        mech.chassis.slots[location].clear()
    for location_value, weapons in dict(slots_data).items():
        for entry in weapons:
            weapon = weapon_from_dict(dict(entry))
            weapon.cd_remaining = float(entry.get("cd", 0.0))
            mech.chassis.slots[MechLocation(str(location_value))].append(weapon)


def mech_from_dict(data: dict[str, Any]) -> Mech:
    """从快照重建机甲；max_hull 恢复后 hull_ratio 口径与受损前一致。

    D8：slots 键入档时清空重挂全武器（副武器延续）；缺键 = 旧档仅主武器
    （Mech 构造挂载口径不变，W8 旧档兼容先例）。
    """
    mech = Mech(
        mech_id=str(data["id"]),
        faction=Faction(str(data["faction"])),
        x=float(data["x"]),
        y=float(data["y"]),
        weapon=weapon_from_dict(dict(data["weapon"])),
        chassis=chassis_from_dict(dict(data["chassis"])),
        pilot=Pilot.from_dict(dict(data["pilot"])) if data.get("pilot") is not None else None,
    )
    mech.max_hull = int(data["max_hull"])
    slots_data = data.get("slots")
    if slots_data is not None:
        _mount_slots_from_snapshot(mech, slots_data)
    return mech


# ------------------------------------------------------------------ 战斗全量快照（W4 存档）


def _command_fields(unit: Unit) -> dict[str, Any]:
    """Unit 协议共用指令状态快照。"""
    return {
        "move_target": list(unit.move_target) if unit.move_target is not None else None,
        "fire_mode": unit.fire_mode.value,
        "guarding": unit.guarding,
        "attack_target_id": unit.attack_target_id,
    }


def _restore_command(unit: Unit, data: dict[str, Any]) -> None:
    """指令状态回填（缺省 = 出厂值，旧档兼容）。"""
    move = data.get("move_target")
    unit.move_target = (float(move[0]), float(move[1])) if move is not None else None
    unit.fire_mode = FireMode(str(data.get("fire_mode", FireMode.FREE.value)))
    unit.guarding = bool(data.get("guarding", False))
    attack = data.get("attack_target_id")
    unit.attack_target_id = str(attack) if attack is not None else None


def unit_battle_to_dict(unit: Unit) -> dict[str, Any]:
    """战斗全量快照（W4）：整备档（mech_to_dict）+ 动态字段 + 多武器槽逐武器 CD。

    kind 分派：mech / vehicle / turret（turret 与 vehicle 同构，kind 区分重建类）。
    """
    if isinstance(unit, Mech):
        data: dict[str, Any] = mech_to_dict(unit)
        data["kind"] = "mech"
        data["heat"] = unit.heat.heat
        data["shutdown_remaining"] = unit.heat.shutdown_remaining
        data["heading"] = unit.heading
        data["weapon_cd"] = unit.weapon.cd_remaining
        # 多武器槽（W2）：逐武器全量（含 wtype 与 cd），重建时清空后重挂。
        data["slots"] = {
            location.value: [{**weapon_to_dict(w), "cd": w.cd_remaining} for w in unit.chassis.slots[location]]
            for location in MechLocation
            if unit.chassis.slots[location]
        }
        data.update(_command_fields(unit))
        return data
    # Vehicle / Turret 同构（Turret 继承 Vehicle，仅缺省 HP 与可动性不同）。
    if not isinstance(unit, Vehicle):
        raise TypeError(f"unsupported unit type for battle snapshot: {type(unit).__name__}")
    data = {
        "kind": "turret" if isinstance(unit, Turret) else "vehicle",
        "id": unit.id,
        "faction": unit.faction.value,
        "x": unit.x,
        "y": unit.y,
        "hp": int(unit.hp),
        "weapon": {**weapon_to_dict(unit.weapon), "cd": unit.weapon.cd_remaining},
    }
    data.update(_command_fields(unit))
    return data


def unit_battle_from_dict(data: dict[str, Any]) -> Unit:
    """从战斗全量快照重建 Unit（动态字段缺省出厂值，旧档/部分缺档兼容）。"""
    kind = str(data.get("kind", "mech"))
    if kind == "mech":
        mech = mech_from_dict(data)
        mech.heat.restore(float(data.get("heat", 0.0)), float(data.get("shutdown_remaining", 0.0)))
        mech.heading = int(data.get("heading", 0))
        mech.weapon.cd_remaining = float(data.get("weapon_cd", 0.0))
        # 多武器槽重建：清空构造期挂载，按快照逐武器重挂（含独立 CD）。
        if "slots" in data:
            _mount_slots_from_snapshot(mech, data["slots"])
        _restore_command(mech, data)
        return mech
    weapon_data = dict(data["weapon"])
    weapon = weapon_from_dict(weapon_data)
    weapon.cd_remaining = float(weapon_data.get("cd", 0.0))
    if kind == "turret":
        unit: Unit = Turret(
            str(data["id"]),
            Faction(str(data["faction"])),
            float(data["x"]),
            float(data["y"]),
            hp=int(data.get("hp", TURRET_DEFAULT_HP)),
            weapon=weapon,
        )
    else:
        unit = Vehicle(
            str(data["id"]),
            Faction(str(data["faction"])),
            float(data["x"]),
            float(data["y"]),
            hp=int(data.get("hp", VEHICLE_DEFAULT_HP)),
            weapon=weapon,
        )
    _restore_command(unit, data)
    return unit


def projectile_to_dict(p: Any) -> dict[str, Any]:
    """飞行中弹丸快照（W4 tester 评审项：弹丸飞行中存档时序）。"""
    return {
        "attacker_id": p.attacker_id,
        "target_id": p.target_id,
        "x": p.x,
        "y": p.y,
        "impact_x": p.impact_x,
        "impact_y": p.impact_y,
        "damage": p.damage,
        "will_hit": p.will_hit,
        "location": p.location.value,
        "speed_px_s": p.speed_px_s,
        "wtype": p.wtype.value,
    }


def projectile_from_dict(data: dict[str, Any]) -> Any:
    """从快照重建弹丸（延迟 import 防循环依赖：ballistic 不依赖 services）。"""
    from pymc2.domain.systems.ballistic import DEFAULT_PROJECTILE_SPEED_PX_S, Projectile

    return Projectile(
        attacker_id=str(data["attacker_id"]),
        target_id=str(data["target_id"]),
        x=float(data["x"]),
        y=float(data["y"]),
        impact_x=float(data["impact_x"]),
        impact_y=float(data["impact_y"]),
        damage=int(data["damage"]),
        will_hit=bool(data["will_hit"]),
        location=MechLocation(str(data.get("location", MechLocation.CT.value))),
        speed_px_s=float(data.get("speed_px_s", DEFAULT_PROJECTILE_SPEED_PX_S)),
        wtype=WeaponType(str(data.get("wtype", WeaponType.BALLISTIC.value))),
    )


# ------------------------------------------------------------------ 战役状态


@dataclass
class CampaignState:
    """战役持久状态：RP 账本、名册（整备层 Mech）、当前任务指针。

    W8 FR-5.1 扩展：mission_globals = 准 ABL 脚本命名全局（str → int/float/bool），
    经 AblInterpreter.globals 绑定同 dict 实现存档恢复；缺键（旧档）默认空表。
    W9 2.19 扩展：inventory = 战利品库存（装备名 list[str]）；序列化缺键默认空表
    （W8 先例，旧档零迁移）。
    B2 扩展：group_index = 官方战役树组指针（currentStage 直源；demo 单指针口径
    恒 0）；completed_missions = 已完成任务 FileName 集合（官方 per-mission
    completed 标志持久化，进组规则可全推导）；树模式下 mission_index 语义 =
    组内任务下标。序列化缺键默认（旧档零迁移）。
    B5 扩展：pilot_pool = 可用驾驶员池（官方 LogisticsData 语义：PR_MSG_ADD/
    REMOVE 指派/撤编 + 战后 newPilotsAvailable 补充；条目 {"name": str,
    "rank": int}）。序列化缺键默认（旧档零迁移）。
    """

    campaign_id: str
    mission_index: int = 0
    requisition_points: int = 0
    roster: list[Mech] = field(default_factory=list)
    mission_globals: dict[str, int | float | bool] = field(default_factory=dict)
    inventory: list[str] = field(default_factory=list)
    group_index: int = 0
    completed_missions: list[str] = field(default_factory=list)
    pilot_pool: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """战役存档快照（名册逐台序列化 + ABL 脚本全局 + 战利品库存 + 组指针 + 驾驶员池）。"""
        return {
            "campaign_id": self.campaign_id,
            "mission_index": self.mission_index,
            "requisition_points": self.requisition_points,
            "roster": [mech_to_dict(mech) for mech in self.roster],
            "mission_globals": dict(self.mission_globals),
            "inventory": list(self.inventory),
            "group_index": self.group_index,
            "completed_missions": list(self.completed_missions),
            "pilot_pool": [dict(entry) for entry in self.pilot_pool],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CampaignState:
        """从存档重建战役状态（mission_globals/inventory/group_index/completed/
        pilot_pool 缺键 → 缺省，旧档兼容零破坏）。"""
        return cls(
            campaign_id=str(data["campaign_id"]),
            mission_index=int(data["mission_index"]),
            requisition_points=int(data["requisition_points"]),
            roster=[mech_from_dict(entry) for entry in data["roster"]],
            mission_globals={str(key): value for key, value in dict(data.get("mission_globals", {})).items()},
            inventory=[str(item) for item in data.get("inventory", ())],
            group_index=int(data.get("group_index", 0)),
            completed_missions=[str(item) for item in data.get("completed_missions", ())],
            pilot_pool=[dict(entry) for entry in data.get("pilot_pool", ())],
        )


def make_roster_mech(mech_id: str, weapon_spec: tuple[str, int, float, float], pilot_name: str) -> Mech:
    """起始名册机甲工厂：hull 100 中型底盘 + 指定武器 + 驾驶员（roster 顺序即参战顺序）。"""
    name, damage, range_px, cooldown_s = weapon_spec
    return Mech(
        mech_id,
        Faction.PLAYER,
        0.0,
        0.0,
        hull=STARTING_ROSTER_HULL,
        weapon=Weapon(name, damage, range_px, cooldown_s),
        pilot=Pilot(pilot_name),
    )


def start_campaign(campaign_id: str = CAMPAIGN_ID_DEMO) -> CampaignState:
    """起始战役：RP 30 + 三机甲名册（R12-A 官方 mc2_01 PlayerPart×3 直源——
    px-01 Werewolf/Large Laser、px-02 Bushwacker/PPC、px-03 Bushwacker/AC10）。"""
    return CampaignState(
        campaign_id=campaign_id,
        requisition_points=STARTING_REQUISITION_POINTS,
        roster=[
            make_roster_mech("px-01", PLAYER_LLASER, "player-gunner"),
            make_roster_mech("px-02", PLAYER_PPC, "player-rookie"),
            make_roster_mech("px-03", PLAYER_AC10, "player-veteran"),
        ],
    )
