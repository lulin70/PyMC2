"""准 ABL 宿主函数单测（W8 U19-U26）：签名校验/未注册报错/P0 函数行为对照
（逐个对照 ablmc2.cpp exec* 语义，见 host.py P0 对照表）。"""

from __future__ import annotations

import pytest

from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.domain.scripting.abl import (
    MAX_GLOBAL_MISSION_VALUES,
    OBJECT_STATUS_DESTROYED,
    OBJECT_STATUS_NORMAL,
    OS_FAILED,
    OS_SUCCESSFUL,
    SCENARIO_TIMER_FIRST,
    AblHost,
    AblRuntimeError,
    HostContext,
    create_default_host,
)
from pymc2.domain.scripting.objective import Objective, ObjectiveSet, ObjectiveType
from pymc2.services.battle_service import BattleService

TILE = 32


def make_battle() -> tuple[BattleService, Mech, Mech]:
    """测试战局：px-01（玩家 @ (5,10)） vs ex-01（敌 @ (15,10)）。"""
    battle = BattleService()
    player = Mech("px-01", Faction.PLAYER, 5 * TILE + 16, 10 * TILE + 16, weapon=Weapon("ppc", 25, 420.0, 2.0))
    enemy = Mech("ex-01", Faction.ENEMY, 15 * TILE + 16, 10 * TILE + 16, weapon=Weapon("mlaser", 15, 360.0, 2.5))
    battle.add_mech(player)
    battle.add_mech(enemy)
    return battle, player, enemy


def make_host(**context_kwargs) -> tuple[AblHost, HostContext]:
    context = HostContext()
    for key, value in context_kwargs.items():
        setattr(context, key, value)
    return create_default_host(context), context


class TestU6SignatureStrings:
    """U6："iir"/"r"/"b" 等 host 签名串校验（ablmc2.cpp L6693 格式对齐）。"""

    def test_valid_signatures_accepted(self) -> None:
        host = AblHost()
        host.register("f_iir", "r", "iir", lambda b, a, c: 0.0)
        host.register("f_r", "r", "r", lambda b, v: 0.0)
        host.register("f_b", "b", "b", lambda b, v: True)
        host.register("f_void", "", "i", lambda b, v: None)
        assert host.function("f_iir").params == "iir"
        assert host.function("f_iir").returns == "r"

    def test_invalid_signature_char_rejected(self) -> None:
        host = AblHost()
        with pytest.raises(ValueError, match="params signature"):
            host.register("bad", "i", "ix", lambda b, v: 0)
        with pytest.raises(ValueError, match="returns signature"):
            host.register("bad2", "z", "i", lambda b, v: 0)

    def test_duplicate_registration_rejected(self) -> None:
        host = AblHost()
        host.register("dup", "i", "", lambda b: 1)
        with pytest.raises(ValueError, match="already registered"):
            host.register("dup", "i", "", lambda b: 1)


class TestU19SignatureValidation:
    """U19：实参型不匹配 → 显式报错（D4）。"""

    def test_arg_type_mismatch(self) -> None:
        host, _ = make_host()
        with pytest.raises(AblRuntimeError, match="arg 1"):
            host.call(None, "objectexists", (123,), 3)  # 需要 c（字符串）给 int
        with pytest.raises(AblRuntimeError, match="arg 2"):
            host.call(None, "settimer", (7, "50"), 3)  # 需要 i 给 str

    def test_arg_count_mismatch(self) -> None:
        host, _ = make_host()
        with pytest.raises(AblRuntimeError, match="expects 1 args"):
            host.call(None, "objectexists", (), 3)
        with pytest.raises(AblRuntimeError, match="expects 2 args"):
            host.call(None, "settimer", (7,), 3)

    def test_bool_not_accepted_as_int_or_string(self) -> None:
        host, _ = make_host()
        with pytest.raises(AblRuntimeError, match="expects 'c'"):
            host.call(None, "getenemycount", (True,), 3)  # bool 不作字符串/整型计

    def test_return_type_mismatch(self) -> None:
        host = AblHost()
        host.register("bad_return", "i", "", lambda b: "oops")
        with pytest.raises(AblRuntimeError, match="declares return"):
            host.call(None, "bad_return", (), 3)
        host.register("void_violation", "", "", lambda b: 5)
        with pytest.raises(AblRuntimeError, match="no return"):
            host.call(None, "void_violation", (), 3)

    def test_int_to_real_coercion(self) -> None:
        host, _ = make_host()
        assert host.call(None, "checktimer", (7,), 3) == 0.0  # int 实参合法（r 收窄）


class TestU20Unregistered:
    """U20：清单外函数 → AblRuntimeError（FR-2.3）。"""

    def test_unknown_function_raises(self) -> None:
        host, _ = make_host()
        with pytest.raises(AblRuntimeError, match="unknown host function 'playspeech'"):
            host.call(None, "playspeech", (1, 2), 4)

    def test_unknown_function_error_has_line(self) -> None:
        host, _ = make_host()
        with pytest.raises(AblRuntimeError) as exc:
            host.call(None, "playspeech", (), 42)
        assert exc.value.line == 42


class TestU21GetTime:
    """U21：gettime 返回 tick 计数，与引擎时钟一致。"""

    def test_tick_count_from_context(self) -> None:
        host, context = make_host()
        context.tick_count = 123
        assert host.call(None, "gettime", (), 1) == 123.0

    def test_interpreter_updates_clock(self) -> None:
        from pymc2.domain.scripting.abl import AblInterpreter, load_abl_script

        source = """
var t: real;
var last: real;
state a;
    t := gettime();
    last := t;
    trans a2;
end;
state a2;
    last := gettime();
end;
"""
        battle = BattleService()
        context = HostContext()
        interp = AblInterpreter(load_abl_script(source), create_default_host(context), context=context)
        interp.tick(battle)
        assert interp.globals["t"] == 1.0
        interp.tick(battle)
        assert interp.globals["last"] == 2.0


class TestU22GetEnemyCount:
    """U22：与 battle 敌方存活数一致。"""

    def test_counts_alive_enemies_of_player_unit(self) -> None:
        battle, player, _ = make_battle()
        host, _ = make_host()
        assert host.call(battle, "getenemycount", ("px-01",), 1) == 1
        enemy = [u for u in battle.mechs.values() if u.faction is Faction.ENEMY][0]
        enemy.apply_damage(MechLocation.CT, 1000.0)
        assert host.call(battle, "getenemycount", ("px-01",), 1) == 0

    def test_unknown_id_defaults_to_global_enemy_count(self) -> None:
        battle, _, _ = make_battle()
        host, _ = make_host()
        assert host.call(battle, "getenemycount", ("",), 1) == 1

    def test_empty_battle_is_zero(self) -> None:
        host, _ = make_host()
        assert host.call(BattleService(), "getenemycount", ("",), 1) == 0


class TestU23ObjectExistsStatus:
    """U23：objectexists/objectstatus 与 battle 单位状态同源。"""

    def test_exists_for_battle_units_only(self) -> None:
        battle, player, _ = make_battle()
        host, _ = make_host()
        assert host.call(battle, "objectexists", ("px-01",), 1) == 1
        assert host.call(battle, "objectexists", ("ghost",), 1) == 0
        assert host.call(battle, "objectexists", ("",), 1) == 0

    def test_status_normal_and_destroyed(self) -> None:
        battle, player, enemy = make_battle()
        host, _ = make_host()
        assert host.call(battle, "objectstatus", ("ex-01",), 1) == OBJECT_STATUS_NORMAL
        enemy.apply_damage(MechLocation.CT, 1000.0)
        assert host.call(battle, "objectstatus", ("ex-01",), 1) == OBJECT_STATUS_DESTROYED
        assert host.call(battle, "objectstatus", ("ghost",), 1) == -1

    def test_status_constants_match_objstatus_h(self) -> None:
        # mclib/objstatus.h L11-20：NORMAL=0, DISABLED=1, DESTROYED=2
        assert OBJECT_STATUS_NORMAL == 0
        assert OBJECT_STATUS_DESTROYED == 2


class TestU24ObjectCreate:
    """U24：生成单位入 battle（位置/阵营参数生效——pending 预构建单位原样入局）。"""

    def test_create_pending_unit(self) -> None:
        battle, _, _ = make_battle()
        pending = Mech("reinf-01", Faction.PLAYER, 100.0, 200.0, weapon=Weapon("mlaser", 15, 380.0, 1.5))
        host, context = make_host()
        context.pending_units["reinf-01"] = pending
        assert host.call(battle, "objectexists", ("reinf-01",), 1) == 0
        assert host.call(battle, "objectcreate", ("reinf-01",), 1) == "reinf-01"
        assert battle.mechs["reinf-01"] is pending  # 预构建对象原样入局（位置/阵营生效）
        assert host.call(battle, "objectexists", ("reinf-01",), 1) == 1

    def test_create_twice_returns_empty(self) -> None:
        battle, _, _ = make_battle()
        host, context = make_host()
        context.pending_units["reinf-01"] = Mech("reinf-01", Faction.PLAYER, 0.0, 0.0)
        host.call(battle, "objectcreate", ("reinf-01",), 1)
        assert host.call(battle, "objectcreate", ("reinf-01",), 1) == ""  # 已入局 → 失败（原版 0 口径）

    def test_create_unknown_returns_empty(self) -> None:
        battle, _, _ = make_battle()
        host, _ = make_host()
        assert host.call(battle, "objectcreate", ("ghost",), 1) == ""


class TestU25Timers:
    """U25：settimer/checktimer 计时器到达判定 ≤1 tick。"""

    def test_set_and_check_roundtrip(self) -> None:
        host, context = make_host()
        context.tick_count = 10
        assert host.call(None, "settimer", (SCENARIO_TIMER_FIRST, 50), 1) == SCENARIO_TIMER_FIRST
        assert context.timers[SCENARIO_TIMER_FIRST] == 60
        assert host.call(None, "checktimer", (SCENARIO_TIMER_FIRST,), 1) == 50.0

    def test_expiry_within_one_tick(self) -> None:
        host, context = make_host()
        context.tick_count = 0
        host.call(None, "settimer", (7, 5), 1)
        for now in (1, 2, 3, 4):
            context.tick_count = now
            assert host.call(None, "checktimer", (7,), 1) > 0.0
        context.tick_count = 5
        assert host.call(None, "checktimer", (7,), 1) == 0.0  # 到期帧判定归零（≤1 tick）

    def test_out_of_range_timer_falls_to_scratch(self) -> None:
        # ablmc2.cpp execSetTimer：越界号 → 计时器 0（暂存）
        host, context = make_host()
        host.call(None, "settimer", (3, 10), 1)  # 3 < SCENARIO_TIMER_FIRST(7)
        assert context.timers[0] == 10
        assert 7 not in context.timers

    def test_unset_timer_is_zero(self) -> None:
        host, _ = make_host()
        assert host.call(None, "checktimer", (8,), 1) == 0.0


class TestU26ObjectivesAndGlobals:
    """U26：setobjectivestatus/getglobalvalue/setglobalvalue 系列生效。"""

    def _objectives(self) -> ObjectiveSet:
        return ObjectiveSet(
            objectives=[
                Objective(id="obj-1", type=ObjectiveType.PRIMARY, description="one"),
                Objective(id="obj-2", type=ObjectiveType.SECONDARY, description="two"),
            ]
        )

    def test_set_objective_status(self) -> None:
        host, context = make_host()
        objectives = self._objectives()
        context.objectives = objectives
        assert host.call(None, "setobjectivestatus", (1, OS_SUCCESSFUL), 1) == OS_SUCCESSFUL
        assert objectives.objectives[0].status.value == "completed"
        assert host.call(None, "setobjectivestatus", (2, OS_FAILED), 1) == OS_FAILED
        assert objectives.objectives[1].status.value == "failed"

    def test_set_objective_unknown_returns_minus_one(self) -> None:
        host, context = make_host()
        context.objectives = self._objectives()
        assert host.call(None, "setobjectivestatus", (9, OS_SUCCESSFUL), 1) == -1
        host_no_objectives, _ = make_host()
        assert host_no_objectives.call(None, "setobjectivestatus", (1, OS_SUCCESSFUL), 1) == -1

    def test_global_values_roundtrip(self) -> None:
        host, context = make_host()
        assert host.call(None, "getglobalvalue", (3,), 1) == 0.0  # 未设置 → 0.0（原版同构）
        host.call(None, "setglobalvalue", (3, 2.5), 1)
        assert host.call(None, "getglobalvalue", (3,), 1) == 2.5

    def test_global_values_out_of_range_silent(self) -> None:
        # ablmc2.cpp execGet/SetGlobalValue：越界静默（读 0.0 / 写忽略）
        host, context = make_host()
        assert host.call(None, "getglobalvalue", (MAX_GLOBAL_MISSION_VALUES,), 1) == 0.0
        host.call(None, "setglobalvalue", (-1, 9.0), 1)
        host.call(None, "setglobalvalue", (MAX_GLOBAL_MISSION_VALUES, 9.0), 1)
        assert context.global_values == {}

    def test_global_slots_capped_at_50(self) -> None:
        assert MAX_GLOBAL_MISSION_VALUES == 50  # code/mission.h L384
