"""tut_01 准 ABL 重写脚本 + 事件对照表（W8 D7/FR-3.3 第二样本，语义手工重写口径）。

与 mc2_01 结构差异（FR-3.3 加验面）：教学关无敌方（fit part1-3 全玩家 team 0），
事件链为「简报计时 → 全员到达集结区（switch/case 分派）→ 机体完好检查
（getarmorpts）」，不使用 transback/objectcreate——与 mc2_01 的增援-交战链互补。

fit 实测布置（tut_01.fit 3 parts，全 team 0）：
- part1（objnum 874, x-2368, y-1600）/ part2（objnum 47, x-2197, y-1643）/
  part3（objnum 45, x-2283, y-1429）。
坐标换算同 mc2_01（×0.25 → px，相对平移落窗，derived:crop 简化）。
"""

from __future__ import annotations

from dataclasses import dataclass

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.domain.scripting.abl import HostContext

TILE_SIZE_PX = 32

# ------------------------------------------------------------------ 脚本时序常量（engine:settimer 语义）
BRIEF_WINDOW_TICKS = 90  # 简报时长（30FPS 口径 3s，derived:教学节奏）

PART_SIZE_PX = 32


@dataclass(frozen=True)
class UnitPlacement:
    """链战局单位：id / 阵营 / tile（basis 引 fit part 实测）。"""

    unit_id: str
    faction: Faction
    tile: tuple[int, int]
    basis: str


PLAYER_PLACEMENTS: tuple[UnitPlacement, ...] = (
    UnitPlacement("tut-01", Faction.PLAYER, (10, 20), "fit:part1(objnum874,x-2368,y-1600)"),
    UnitPlacement("tut-02", Faction.PLAYER, (11, 20), "fit:part2(objnum47,x-2197,y-1643)"),
    UnitPlacement("tut-03", Faction.PLAYER, (10, 21), "fit:part3(objnum45,x-2283,y-1429)"),
)
# 集结区（fit 玩家位东南向 derived:教学集结点 tile (14,23)，半径 2.5 tile）。
STAGING_AREA_TILE = (14, 23)
STAGING_AREA_RADIUS_PX = 80.0


def _tile_center_px(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + PART_SIZE_PX / 2)


def build_chain_battle() -> list[Mech]:
    """链战局单位：教学编队三台（fit part1-3，无敌方——事件链引用面）。"""
    return [
        Mech(p.unit_id, p.faction, *_tile_center_px(p.tile), weapon=Weapon("mlaser", 15, 380.0, 1.5))
        for p in PLAYER_PLACEMENTS
    ]


def build_chain_context(objectives: object) -> HostContext:
    """链会话 HostContext：无 pending 增援；目标集注入（setobjectivestatus 写入面）。"""
    context = HostContext()
    context.objectives = objectives
    return context


# ------------------------------------------------------------------ 准 ABL 源（语义手工重写）

TUT_01_SOURCE = """
// tut_01 准 ABL 重写（W8 FR-3.3 第二样本：教学关，结构差异 = switch/case + getarmorpts）
// 状态机：intro(初始) -> brief -> move_order -> hold
var
    arrived: integer;

state intro;
    settimer(7, 90);
    trans brief;
end;

state brief;
    if checktimer(7) = 0 then begin
        setobjectivestatus(1, 1);
        trans move_order;
    end;
end;

state move_order;
    arrived := 0;
    if inarea("tut-01", 464.0, 752.0, 80.0, 1) then arrived := arrived + 1;
    if inarea("tut-02", 464.0, 752.0, 80.0, 1) then arrived := arrived + 1;
    if inarea("tut-03", 464.0, 752.0, 80.0, 1) then arrived := arrived + 1;
    switch arrived of
        case 3: begin
            setobjectivestatus(2, 1);
            trans hold;
        end;
        default: begin
            if getarmorpts("tut-01") < 1 then begin
                setobjectivestatus(3, 2);
                trans hold;
            end;
        end;
    endswitch;
end;

state hold;
end;
"""

# 事件常量（I4 程序化断言源）。
EVENT_TRANS_BRIEF = "trans:brief"
EVENT_OBJECTIVE_1_DONE = "setobjectivestatus:1:1"
EVENT_TRANS_MOVE_ORDER = "trans:move_order"
EVENT_OBJECTIVE_2_DONE = "setobjectivestatus:2:1"
EVENT_TRANS_HOLD = "trans:hold"
EVENT_OBJECTIVE_3_FAILED = "setobjectivestatus:3:2"


def derive_schedule(*, arrive_tick: int) -> dict[str, tuple[int, str]]:
    """事件对照表（FR-3.2 口径）：事件 → (推导 tick, 取证来源)；验收容差 ≤1 tick。

    推导式（engine 语义）：settimer(7,B) @1 → 到期 @1+B（brief 体 @1+B：目标 1 完成
    + trans:move_order）；move_order 体 @2+B 起每 tick 数到达数；全员入区 @arrive_tick
    （驱动事件，inarea 语义）。
    """
    return {
        EVENT_TRANS_BRIEF: (1, "engine:initial-state-once(trans next-tick)"),
        EVENT_OBJECTIVE_1_DONE: (1 + BRIEF_WINDOW_TICKS, "engine:settimer(7,90)@1 expiry"),
        EVENT_TRANS_MOVE_ORDER: (1 + BRIEF_WINDOW_TICKS, "engine:trans next-tick"),
        EVENT_OBJECTIVE_2_DONE: (arrive_tick, "derived:staging point + engine:inarea"),
        EVENT_TRANS_HOLD: (arrive_tick, "engine:trans next-tick"),
    }
