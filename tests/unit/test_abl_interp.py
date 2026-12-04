"""准 ABL 解释器单测（W8 U9-U18）：逐语句求值、FSM 初始态/trans/transback、
全局存活、routine 单层调用、case 分派、tick 精度、死循环防护、运行时错误行号。"""

from __future__ import annotations

import pytest

from pymc2.domain.scripting.abl import (
    LOOP_ITERATION_LIMIT,
    AblInterpreter,
    AblRuntimeError,
    AblSyntaxError,
    HostContext,
    create_default_host,
    load_abl_script,
)
from pymc2.services.battle_service import BattleService


def make_interpreter(
    source: str, *, globals: dict | None = None, objectives=None
) -> tuple[AblInterpreter, BattleService, HostContext]:
    """测试辅助：脚本 + 缺省宿主 + 空战局（interpreter 单测不依赖战局语义）。"""
    context = HostContext()
    context.objectives = objectives
    battle = BattleService()
    interpreter = AblInterpreter(
        load_abl_script(source), create_default_host(context), globals=globals, context=context
    )
    return interpreter, battle, context


class TestU9StatementEvaluation:
    """U9：U1 各 AST 求值结果正确（赋值/分支/循环计数）。"""

    def test_assignment_arithmetic(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
var y: real;
state only;
    x := 1 + 2 * 3;
    y := 7 / 2;
    x := x - 1;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["x"] == 6
        assert interp.globals["y"] == 3.5

    def test_if_else_branches(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
state only;
    if x = 0 then x := 1;
    else x := 2;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["x"] == 1

    def test_while_counts_to_target(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
state only;
    while x < 10 do x := x + 1;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["x"] == 10

    def test_repeat_until(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
state only;
    repeat
        x := x + 2;
    until x >= 6;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["x"] == 6

    def test_for_to_and_downto(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
var i: integer;
state only;
    for i := 1 to 4 do x := x + i;
    for i := 4 downto 1 do x := x - 1;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["x"] == 6
        assert interp.globals["i"] == 1

    def test_compound_and_switch_default(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
state only;
    begin
        x := 99;
    end;
    switch x of
        case 1: x := 1;
        default: x := 42;
    endswitch;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["x"] == 42


class TestU10InitialState:
    """U10：tick 从首 state 开始执行。"""

    def test_first_state_is_initial(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var hit: integer;
state starter;
    hit := 7;
end;
state other;
    hit := 8;
end;
"""
        )
        assert interp.current_state == "starter"
        interp.tick(battle)
        assert interp.globals["hit"] == 7
        assert interp.current_state == "starter"  # 无 trans 保持


class TestU11TransNextTick:
    """U11：trans 后下一 tick 执行目标态；事件序记录（D3 tick 边界语义）。"""

    def test_transition_applies_next_tick(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var log: integer;
state first;
    log := 1;
    trans second;
end;
state second;
    log := 2;
end;
"""
        )
        events = interp.tick(battle)
        assert interp.current_state == "second"  # tick 边界已切
        assert interp.globals["log"] == 1  # 首态体已执行，目标态体未执行
        assert "trans:second" in events
        events = interp.tick(battle)
        assert interp.globals["log"] == 2  # 下一 tick 执行目标态体
        assert events == []  # 迁移事件只记一次

    def test_multiple_trans_same_tick_last_wins(self) -> None:
        interp, battle, _ = make_interpreter(
            """
state first;
    trans second;
    trans third;
end;
state second;
end;
state third;
end;
"""
        )
        interp.tick(battle)
        assert interp.current_state == "third"


class TestU12TransBack:
    """U12：返回迁移前态。"""

    def test_transback_returns_to_previous(self) -> None:
        interp, battle, _ = make_interpreter(
            """
state alpha;
    trans beta;
end;
state beta;
    transback;
end;
"""
        )
        assert "trans:beta" in interp.tick(battle)
        assert interp.current_state == "beta"
        assert "transback:alpha" in interp.tick(battle)
        assert interp.current_state == "alpha"

    def test_transback_without_history_raises(self) -> None:
        interp, battle, _ = make_interpreter(
            """
state only;
    transback;
end;
"""
        )
        with pytest.raises(AblRuntimeError, match="no previous state"):
            interp.tick(battle)


class TestU13GlobalsSurvival:
    """U13：跨态/跨帧全局变量保持；host 侧可读写（D3）。"""

    def test_globals_survive_states_and_frames(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var counter: integer;
state a;
    counter := counter + 1;
    trans b;
end;
state b;
    counter := counter + 1;
    trans a;
end;
"""
        )
        interp.tick(battle)  # a: counter=1 → b
        interp.tick(battle)  # b: counter=2 → a
        interp.tick(battle)  # a: counter=3
        assert interp.globals["counter"] == 3

    def test_host_side_read_write(self) -> None:
        interp, battle, context = make_interpreter(
            """
var counter: integer;
state a;
    counter := counter + 1;
    trans b;
end;
state b;
    trans a;
end;
"""
        )
        interp.tick(battle)  # a: counter=1 → b
        context.script_globals["counter"] = 100  # 宿主侧写（同一 dict 桥）
        interp.tick(battle)  # b → a
        interp.tick(battle)  # a: counter=100+1
        assert interp.globals["counter"] == 101


class TestU14Routine:
    """U14：单层调用求值正确；局部变量不污染全局。"""

    def test_single_level_call_with_return(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var r: integer;
routine add(a: integer, b: integer): integer;
    return a + b;
end;
state only;
    r := add(2, 3);
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["r"] == 5

    def test_locals_do_not_leak_to_globals(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var r: integer;
routine work(): integer;
    var tmp: integer;
    tmp := 123;
    return tmp;
end;
state only;
    r := work();
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["r"] == 123
        assert "tmp" not in interp.globals

    def test_nested_call_rejected(self) -> None:
        interp, battle, _ = make_interpreter(
            """
routine inner(): integer;
    return 1;
end;
routine outer(): integer;
    return inner();
end;
state only;
    trans outer_guard;
end;
state outer_guard;
end;
"""
        )
        # 嵌套调用在求值 outer() 时显式报错
        script = interp.script
        interp._frame = None  # 显式清帧（直测调用语义）
        with pytest.raises(AblRuntimeError, match="nested routine call"):
            interp._call_routine(script.routines[1], (), 0, battle)

    def test_undeclared_assignment_rejected(self) -> None:
        interp, battle, _ = make_interpreter(
            """
state only;
    ghost := 1;
end;
"""
        )
        with pytest.raises(AblRuntimeError, match="undeclared variable"):
            interp.tick(battle)


class TestU15CaseDispatch:
    """U15：整型匹配 + 默认分支。"""

    def test_case_branch_match(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
var r: integer;
state only;
    x := 2;
    switch x of
        case 1: r := 10;
        case 2: r := 20;
        default: r := 30;
    endswitch;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["r"] == 20

    def test_default_branch(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
var r: integer;
state only;
    x := 9;
    switch x of
        case 1: r := 10;
        default: r := 99;
    endswitch;
end;
"""
        )
        interp.tick(battle)
        assert interp.globals["r"] == 99


class TestU16TickPrecision:
    """U16：条件满足帧 == 触发帧（≤1 tick 误差口径，FR-3.2 同源）。"""

    def test_condition_true_frame_is_event_frame(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
state a;
    if x = 3 then trans done;
end;
state done;
end;
"""
        )
        # 逐 tick 计数到 3：第 3 帧条件成立 → 事件在当帧记录
        for expected in range(1, 6):
            interp.globals["x"] = expected
            events = interp.tick(battle)
            if expected == 3:
                assert "trans:done" in events
            else:
                assert events == []

    def test_timer_expiry_frame(self) -> None:
        interp, battle, context = make_interpreter(
            """
var fired: integer;
state a;
    if checktimer(7) = 0 then fired := 1;
end;
"""
        )
        interp.tick(battle)  # tick 1：直接判 0（未设置计时器）
        assert interp.globals["fired"] == 1
        context.set_timer(7, 5, context.tick_count)
        interp.globals["fired"] = 0
        interp.tick(battle)  # tick 2：剩余 4
        assert interp.globals["fired"] == 0
        interp.tick(battle)  # tick 3：剩余 3
        for _ in range(2):
            interp.tick(battle)
        assert interp.globals["fired"] == 0  # tick 5：剩余 1
        interp.tick(battle)  # tick 6：到期
        assert interp.globals["fired"] == 1


class TestU17LoopGuard:
    """U17：state 体单 tick 内 while 有迭代上限 → 显式报错不挂死。"""

    def test_while_iteration_cap(self) -> None:
        interp, battle, _ = make_interpreter(
            """
var x: integer;
state only;
    while true do x := x + 1;
end;
"""
        )
        with pytest.raises(AblRuntimeError, match="iterations"):
            interp.tick(battle)

    def test_cap_constant_reasonable(self) -> None:
        assert LOOP_ITERATION_LIMIT == 10_000


class TestU18RuntimeErrors:
    """U18：未定义变量/host 异常 → AblRuntimeError 含行号，不崩调用方。"""

    def test_undefined_variable_has_line(self) -> None:
        interp, battle, _ = make_interpreter(
            """
state only;
    trans wait;
end;
state wait;
    x := missing + 1;
end;
"""
        )
        interp.tick(battle)
        with pytest.raises(AblRuntimeError) as exc:
            interp.tick(battle)
        assert exc.value.line == 6

    def test_unknown_host_function_has_line(self) -> None:
        interp, battle, _ = make_interpreter(
            """
state only;
    ghostcall(1);
end;
"""
        )
        with pytest.raises(AblRuntimeError, match="unknown host function") as exc:
            interp.tick(battle)
        assert exc.value.line == 3

    def test_caller_survives_runtime_error(self) -> None:
        """错误显式抛出但解释器实例不损坏（FR-5.3 不崩主循环口径）。"""
        interp, battle, _ = make_interpreter(
            """
state only;
    ghostcall(1);
end;
"""
        )
        with pytest.raises(AblRuntimeError):
            interp.tick(battle)
        assert interp.tick_count == 1  # 解释器状态完好，可继续（如被上层捕获）

    def test_syntax_error_has_line(self) -> None:
        with pytest.raises(AblSyntaxError) as exc:
            load_abl_script("state only;\n    x := ;\nend;\n")
        assert exc.value.line == 2
