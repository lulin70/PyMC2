"""Trigger DSL（M6）：declarative 条件-动作对，JSON 可加载。

条件五种（MC2 TriggerSystem 情形的最小集）：
- tick_reached        {tick: N}                     战局时钟到达 N 帧
- enemy_destroyed     {count?: N}                   累计摧毁敌机甲 ≥ N（缺省 = 敌全灭）
- unit_below_hull     {unit_id, ratio}              该机甲完好率 < ratio（死亡亦触发）
- unit_in_region      {unit_id, rect: [x0,y0,x1,y1]} 机甲 tile 位于矩形区域内（tile 坐标）
- allies_destroyed    {count?: N}                   累计损毁己方机甲 ≥ N（缺省 = 己方全灭）

动作五种：
- spawn_reinforcement {faction, mechs: [{id, tile, hull?, damage?...}]}  空投增援
- victory / defeat    {}                            设置战局结局（outcome）
- grant_rp            {amount: N}                   RP 奖励（入账战役状态，若有）
- show_message        {text: str}                   战报消息

battle_service.tick 经 tick_hook 驱动引擎逐帧评估（mission_script.ScriptEngine）；
本模块保持 declarative + 纯求值函数，对 services 层仅 TYPE_CHECKING 引用（无运行时环）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, Mech, Weapon
from pymc2.domain.entities.pilot import Pilot
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.unit import Unit
from pymc2.domain.entities.vehicle import Vehicle
from pymc2.domain.mission_systems import GATE_OPEN_RADIUS_PX, ArtilleryStrike, Gate

if TYPE_CHECKING:
    from pymc2.domain.scripting.mission_script import ScriptContext
    from pymc2.services.battle_service import BattleService

CONDITION_KINDS: frozenset[str] = frozenset(
    {"tick_reached", "enemy_destroyed", "unit_below_hull", "unit_in_region", "allies_destroyed"}
)
ACTION_KINDS: frozenset[str] = frozenset(
    {
        "spawn_reinforcement",
        "victory",
        "defeat",
        "grant_rp",
        "show_message",
        # G1 任务内容系统（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G1）——
        # 脚本动作为主触发路径（非孤儿契约：触发即调用）。
        "set_weather",  # weather.cpp 语义 MVP（clear/rain）
        "set_day_cycle",  # W6 昼夜循环（gamecam.cpp:566 day2Night 概念同构——演化参数不公开）
        "add_minefield",  # 布雷场（tile 武装）
        "artillery_strike",  # artlry.cpp 弹幕召唤
        "spawn_gate",  # gate.cpp 建筑门
    }
)

REQUIRED_CONDITION_PARAMS: dict[str, tuple[str, ...]] = {
    "tick_reached": ("tick",),
    "enemy_destroyed": (),
    "unit_below_hull": ("unit_id", "ratio"),
    "unit_in_region": ("unit_id", "rect"),
    "allies_destroyed": (),
}
REQUIRED_ACTION_PARAMS: dict[str, tuple[str, ...]] = {
    "spawn_reinforcement": ("faction", "mechs"),
    "victory": (),
    "defeat": (),
    "grant_rp": ("amount",),
    "show_message": ("text",),
    # G1：必需/可选参数（可选走 .get 缺省——loader 只校验必需）。
    "set_weather": ("mode",),
    "set_day_cycle": ("period_s",),
    "add_minefield": ("rect",),
    "artillery_strike": ("x", "y"),
    "spawn_gate": ("tiles",),
}

OUTCOME_VICTORY = "victory"
OUTCOME_DEFEAT = "defeat"


@dataclass(frozen=True)
class TriggerCondition:
    """声明式条件：kind 白名单 + 参数包（loader 校验 kind 与必需参数）。"""

    kind: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TriggerAction:
    """声明式动作：kind 白名单 + 参数包。"""

    kind: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Trigger:
    """触发器：条件满足 → 依序执行动作；once/cooldown 门控照 PyCC2 TriggerSystem 精神。

    once=True 触发一次后永久沉默；cooldown_ticks>0 触发后 N 帧内不再触发
    （0 = 条件持续满足时每帧触发）。
    """

    trigger_id: str
    condition: TriggerCondition
    actions: tuple[TriggerAction, ...]
    once: bool = True
    cooldown_ticks: int = 0


# ------------------------------------------------------------------ 条件求值


def destroyed_count(battle: BattleService, faction: Faction) -> int:
    """指定阵营的累计损毁机甲数（阵亡实体保留在 battle.mechs 中）。"""
    return sum(1 for mech in battle.mechs.values() if mech.faction is faction and not mech.alive)


def evaluate_condition(condition: TriggerCondition, battle: BattleService, tick_count: int) -> bool:
    """求值单个条件（battle 上下文 + 引擎帧计数）。未知 kind 显式报错。"""
    kind = condition.kind
    params = condition.params
    if kind == "tick_reached":
        return tick_count >= int(params["tick"])
    if kind == "enemy_destroyed":
        return _destroyed_threshold(battle, Faction.ENEMY, params)
    if kind == "allies_destroyed":
        return _destroyed_threshold(battle, Faction.PLAYER, params)
    if kind == "unit_below_hull":
        mech = battle.mechs.get(str(params["unit_id"]))
        return mech is not None and mech.hull_ratio < float(params["ratio"])
    if kind == "unit_in_region":
        mech = battle.mechs.get(str(params["unit_id"]))
        if mech is None:
            return False
        x0, y0, x1, y1 = (int(v) for v in params["rect"])
        tx, ty = mech.tile
        return x0 <= tx <= x1 and y0 <= ty <= y1
    raise ValueError(f"unknown condition kind: {kind!r}")


def _destroyed_threshold(battle: BattleService, faction: Faction, params: dict[str, Any]) -> bool:
    """阵营损毁阈值：有 count → 累计损毁 ≥ count；无 count → 该阵营全灭。"""
    destroyed = destroyed_count(battle, faction)
    if "count" in params:
        return destroyed >= int(params["count"])
    total = sum(1 for mech in battle.mechs.values() if mech.faction is faction)
    return total > 0 and destroyed == total


# ------------------------------------------------------------------ 动作执行


def apply_action(action: TriggerAction, context: ScriptContext) -> None:
    """执行单个动作（写 ScriptContext，可回写战役状态）。未知 kind 显式报错。"""
    kind = action.kind
    params = action.params
    if kind == "spawn_reinforcement":
        _spawn_reinforcement(params, context)
        return
    if kind == "victory":
        context.outcome = OUTCOME_VICTORY
        return
    if kind == "defeat":
        context.outcome = OUTCOME_DEFEAT
        return
    if kind == "grant_rp":
        amount = int(params["amount"])
        context.granted_rp += amount
        if context.campaign is not None:
            context.campaign.requisition_points += amount
        return
    if kind == "show_message":
        context.messages.append(str(params["text"]))
        return
    if kind == "set_weather":  # G1：weather.cpp 语义 MVP；A5 扩 snow 档
        context.battle.systems.set_weather(str(params["mode"]))
        return
    if kind == "set_light":  # A5：昼夜太阳仰角（camera.cpp DayLightPitch 键语义）
        context.battle.systems.set_light_pitch(float(params["pitch"]))
        return
    if kind == "set_day_cycle":  # W6：昼夜循环开启（可选 start_pitch；周期缺省 600s）
        context.battle.systems.set_day_cycle(
            float(params["period_s"]), start_pitch=float(params.get("start_pitch", 90.0))
        )
        return
    if kind == "add_minefield":  # G1：布雷场（rect = [x0, y0, x1, y1] tile 闭区间）
        x0, y0, x1, y1 = (int(v) for v in params["rect"])
        context.battle.systems.add_minefield(frozenset((x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)))
        return
    if kind == "artillery_strike":  # G1：artlry.cpp 弹幕（可选 shells/delay/interval/seed）
        context.battle.systems.strikes.append(
            ArtilleryStrike(
                target=(float(params["x"]), float(params["y"])),
                shells=int(params.get("shells", 6)),
                delay_s=float(params.get("delay", 1.0)),
                interval_s=float(params.get("interval", 0.4)),
                seed=int(params.get("seed", 0)),
            )
        )
        return
    if kind == "spawn_gate":  # G1：gate.cpp 建筑门（可选 faction/open_radius）
        tiles = frozenset((int(t[0]), int(t[1])) for t in params["tiles"])
        context.battle.systems.spawn_gate(
            Gate(
                gate_id=f"gate-{len(context.battle.systems.gates) + 1}",
                tiles=tiles,
                faction=params.get("faction"),
                open_radius_px=float(params.get("open_radius", GATE_OPEN_RADIUS_PX)),
            )
        )
        return
    raise ValueError(f"unknown action kind: {kind!r}")


def _spawn_reinforcement(params: dict[str, Any], context: ScriptContext) -> None:
    """空投增援：按 mechs 快照列表生成单位入局（id 撞车显式报错）。

    P2 单位谱系：条目可选 kind 字段分派对象类（"mech" 缺省容错 / "vehicle" / "turret"，
    docs/P2_DESIGN_20261121.md §4）；载具/炮塔复用 hull/damage/range_px/cooldown_s
    参数键（pilot_name 仅 mech 消费），无热量语义由实体构造强制（heat_per_shot=0）。
    """
    faction = Faction(str(params["faction"]))
    battle = context.battle
    for spec in params["mechs"]:
        unit_id = str(spec["id"])
        if unit_id in battle.mechs:
            raise ValueError(f"reinforcement id already exists: {unit_id!r}")
        tile_x, tile_y = (int(v) for v in spec["tile"])
        x = tile_x * TILE_SIZE_PX + TILE_SIZE_PX / 2
        y = tile_y * TILE_SIZE_PX + TILE_SIZE_PX / 2
        kind = str(spec.get("kind", "mech"))
        if kind == "vehicle":
            unit: Unit = Vehicle(
                unit_id,
                faction,
                x,
                y,
                hp=int(spec.get("hull", 80)),
                weapon=Weapon(
                    "autocannon",
                    int(spec.get("damage", 12)),
                    float(spec.get("range_px", 400.0)),
                    float(spec.get("cooldown_s", 2.0)),
                ),
            )
        elif kind == "turret":
            unit = Turret(
                unit_id,
                faction,
                x,
                y,
                hp=int(spec.get("hull", 60)),
                weapon=Weapon(
                    "autocannon",
                    int(spec.get("damage", 12)),
                    float(spec.get("range_px", 400.0)),
                    float(spec.get("cooldown_s", 2.0)),
                ),
            )
        elif kind == "mech":
            unit = Mech(
                unit_id,
                faction,
                x,
                y,
                hull=int(spec.get("hull", 100)),
                weapon=Weapon(
                    "mlaser",
                    int(spec.get("damage", 15)),
                    float(spec.get("range_px", 360.0)),
                    float(spec.get("cooldown_s", 2.5)),
                ),
                pilot=Pilot(str(spec["pilot_name"])) if spec.get("pilot_name") is not None else None,
            )
        else:
            raise ValueError(f"reinforcement {unit_id!r}: unknown unit kind {kind!r} (known: mech/vehicle/turret)")
        battle.add_mech(unit)
        context.spawned_unit_ids.append(unit_id)
