"""mc2_01 准 ABL 重写脚本 + 事件对照表（W8 D7/FR-3，语义手工重写口径）。

取证来源标注约定（FR-3.1，逐条可审计）：
- ``fit:partN``：单位/位置依据官方 mc2_01.fit [PartN] 实测（mission_pak.load_mission_fit）；
- ``engine:<语义>``：事件时序依据原版引擎语义（ablmc2.cpp exec* / ablrtn.cpp
  transState tick 边界 / timing.h 计时器）；
- ``derived:<口径>``：官方脚本文本缺失下的语义推导（诚实标注，非取证断言）。

fit 实测布置（mc2_01.fit 29 parts，team 0=玩家 / team 1=敌）：
- 玩家编队 part1-3（objnum 45/874/874，x≈2368-2539, y≈-2069--1941）；
- 东簇 part4/5/12/28（objnum 328，x≈2837-2923, y≈2112-2197）——事件链交战对象；
- 东南簇 part10/11/27/29（objnum 201，x≈3264-3563, y≈1984）——增援会合目标点；
- 西北/远西/远东簇 part6-9/13-26（事件链外，不入链战局，见 build_chain_battle 注）。

坐标换算：MC2 128 world units/tile = PyMC2 32 px/tile（×0.25，mission_pak_builder
同式）；fit 绝对坐标 → 相对玩家编队平移落 40×40 窗内（derived:crop 窗口简化）。
"""

from __future__ import annotations

from dataclasses import dataclass

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.domain.entities.unit import Unit
from pymc2.domain.scripting.abl import HostContext

TILE_SIZE_PX = 32

# ------------------------------------------------------------------ 脚本时序常量（engine:settimer 语义）
REINF_WINDOW_TICKS = 150  # 增援入场窗口（30FPS 口径 5s，derived:增援节奏）
REINF_ARRIVE_WINDOW_TICKS = 120  # 增援会合时限（derived:超时目标失败）
TRAINING_HULL_FLOOR = 0  # tut_01 保持机体完好阈值（engine:getarmorpts）

# ------------------------------------------------------------------ fit 布置 → 链战局单位（PyMC2 tile）


@dataclass(frozen=True)
class UnitPlacement:
    """链战局单位：id / 阵营 / tile（各字段取证来源见 basis）。"""

    unit_id: str
    faction: Faction
    tile: tuple[int, int]
    basis: str


PLAYER_PLACEMENTS: tuple[UnitPlacement, ...] = (
    UnitPlacement("lance-01", Faction.PLAYER, (18, 6), "fit:part1(objnum45,x2496,y-1941)"),
    UnitPlacement("lance-02", Faction.PLAYER, (17, 6), "fit:part2(objnum874,x2368,y-1941)"),
    UnitPlacement("lance-03", Faction.PLAYER, (18, 5), "fit:part3(objnum874,x2539,y-2069)"),
)
EAST_PLACEMENTS: tuple[UnitPlacement, ...] = (
    UnitPlacement("east-01", Faction.ENEMY, (21, 38), "fit:part4(objnum328,x2880,y2112)"),
    UnitPlacement("east-02", Faction.ENEMY, (20, 38), "fit:part5(objnum328,x2837,y2112)"),
    UnitPlacement("east-03", Faction.ENEMY, (22, 38), "fit:part12(objnum328,x2923,y2112)"),
    UnitPlacement("east-04", Faction.ENEMY, (22, 37), "fit:part28(objnum328,x2923,y2197)"),
)
# 东南目标点（fit:part10/11/27/29 簇中心 tile (24,37)，derived:会合区半径 2 tile）。
SE_AREA_TILE = (24, 37)
SE_AREA_RADIUS_PX = 64.0
# 东簇警戒区（fit:part4/5/12/28 簇中心 tile (21,38)，derived:警戒半径 3.5 tile）。
EAST_AREA_TILE = (21, 38)
EAST_AREA_RADIUS_PX = 112.0

_REINF_WEAPON = Weapon("mlaser", 15, 380.0, 1.5)
_ENEMY_WEAPON = Weapon("mlaser", 15, 360.0, 2.5)


def _tile_center_px(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2)


def build_chain_battle() -> tuple[list[Mech], dict[str, Unit]]:
    """链战局单位：玩家编队 + 东簇敌方（事件链引用面）；增援为 pending 备用单位
    （objectcreate 入局，原版 Exists=0 语义）。

    fit 事件链外簇（西北/远西/远东）不入链战局——对照表口径以事件链引用为准（§6 留痕）。
    """
    units = [
        Mech(
            p.unit_id,
            p.faction,
            *_tile_center_px(p.tile),
            weapon=_REINF_WEAPON if p.faction is Faction.PLAYER else _ENEMY_WEAPON,
        )
        for p in (*PLAYER_PLACEMENTS, *EAST_PLACEMENTS)
    ]
    pending: dict[str, Unit] = {
        "reinf-01": Mech("reinf-01", Faction.PLAYER, *_tile_center_px((16, 12)), weapon=_REINF_WEAPON),
        "reinf-02": Mech("reinf-02", Faction.PLAYER, *_tile_center_px((17, 12)), weapon=_REINF_WEAPON),
    }
    return units, pending


def build_chain_context(objectives: object) -> HostContext:
    """链会话 HostContext：pending 增援 + 目标集（setobjectivestatus 写入面）。"""
    context = HostContext()
    _, pending = build_chain_battle()
    context.pending_units.update(pending)
    context.objectives = objectives
    return context


# ------------------------------------------------------------------ 准 ABL 源（语义手工重写）

MC2_01_SOURCE = """
// mc2_01 准 ABL 重写（W8 FR-3：语义手工重写口径，无官方脚本文本）
// 状态机：patrol_setup(初始) -> patrol_watch <-> engage_east -> reinforcement
//         -> reinf_watch -> done
// 事件依据：fit 单位布置（见 EAST_PLACEMENTS/EAST_AREA_TILE 注）+ 引擎计时器/
// transState tick 边界语义；增援/会合节奏为语义推导（derived）。
var
    east_cleared: integer;

routine east_down(): integer;
    var down: integer;
    down := 0;
    if objectstatus("east-01") = 2 then down := down + 1;
    if objectstatus("east-02") = 2 then down := down + 1;
    if objectstatus("east-03") = 2 then down := down + 1;
    if objectstatus("east-04") = 2 then down := down + 1;
    return down;
end;

state patrol_setup;
    settimer(7, 150);
    trans patrol_watch;
end;

state patrol_watch;
    if inarea("lance-01", 688.0, 1232.0, 112.0, 1) then trans engage_east;
    if checktimer(7) = 0 then trans reinforcement;
end;

state engage_east;
    if east_down() = 4 then begin
        if east_cleared = 0 then begin
            setobjectivestatus(1, 1);
            east_cleared := 1;
        end;
        transback;
    end;
end;

state reinforcement;
    objectcreate("reinf-01");
    objectcreate("reinf-02");
    settimer(8, 120);
    trans reinf_watch;
end;

state reinf_watch;
    if inarea("reinf-01", 784.0, 1200.0, 64.0, 1) then begin
        setobjectivestatus(2, 1);
        trans done;
    end;
    if checktimer(8) = 0 then begin
        setobjectivestatus(2, 2);
        trans done;
    end;
end;

state done;
end;
"""

# 事件常量（与源内字面量一一对应，测试据此程序化断言 I3）。
EVENT_SETTIMER_REINF = "settimer:7"  # 未入事件流（计时器非动作函数），留痕用
EVENT_TRANS_WATCH = "trans:patrol_watch"
EVENT_TRANS_ENGAGE = "trans:engage_east"
EVENT_TRANS_REINFORCE = "trans:reinforcement"
EVENT_OBJECT_CREATE_1 = "objectcreate:reinf-01"
EVENT_OBJECT_CREATE_2 = "objectcreate:reinf-02"
EVENT_TRANS_REINF_WATCH = "trans:reinf_watch"
EVENT_OBJECTIVE_1_DONE = "setobjectivestatus:1:1"
EVENT_TRANSBACK_WATCH = "transback:patrol_watch"
EVENT_OBJECTIVE_2_DONE = "setobjectivestatus:2:1"
EVENT_OBJECTIVE_2_FAILED = "setobjectivestatus:2:2"
EVENT_TRANS_DONE = "trans:done"


def derive_schedule(*, enter_tick: int, clear_tick: int, arrive_tick: int) -> dict[str, tuple[int, str]]:
    """事件对照表（FR-3.2）：事件 → (推导 tick, 取证来源)；验收容差 ≤1 tick。

    推导式（engine 语义）：
    - patrol_setup 首态单次执行 @1（trans 下一 tick 生效）；
    - settimer(7,W) @1 → 到期 @1+W → trans:reinforcement；objectcreate @2+W（reinforcement 体）；
    - 玩家入区（inarea 语义）/ 东簇全灭（objectstatus 语义）/ 增援入区 为驱动事件，
      推导 tick = 驱动帧（战局实际推进给出）。
    """
    return {
        EVENT_TRANS_WATCH: (1, "engine:initial-state-once(trans next-tick)"),
        EVENT_TRANS_ENGAGE: (enter_tick, "fit:part4/5/12/28 east cluster + engine:inarea"),
        EVENT_OBJECTIVE_1_DONE: (clear_tick, "engine:objectstatus(destroyed)x4 + objective"),
        EVENT_TRANSBACK_WATCH: (clear_tick, "engine:transback(prev-state)"),
        EVENT_TRANS_REINFORCE: (1 + REINF_WINDOW_TICKS, "engine:settimer(7,150)@1 expiry"),
        EVENT_OBJECT_CREATE_1: (2 + REINF_WINDOW_TICKS, "derived:reinforcement + engine:objectcreate"),
        EVENT_OBJECT_CREATE_2: (2 + REINF_WINDOW_TICKS, "derived:reinforcement + engine:objectcreate"),
        EVENT_TRANS_REINF_WATCH: (2 + REINF_WINDOW_TICKS, "engine:trans next-tick"),
        EVENT_OBJECTIVE_2_DONE: (arrive_tick, "fit:part10/11/27/29 SE point + engine:inarea"),
        EVENT_TRANS_DONE: (arrive_tick, "engine:trans next-tick"),
    }
