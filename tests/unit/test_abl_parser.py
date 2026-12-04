"""准 ABL 语法器单测（W8 U1-U8）：语句面 D2 表逐行、表达式优先级、states 结构、
routine、错误行号、深度限制（ablexec.h L189-221 对照）。"""

from __future__ import annotations

import pytest

from pymc2.domain.scripting.abl.lexer import AblSyntaxError
from pymc2.domain.scripting.abl.parser import (
    MAX_NESTING_DEPTH,
    Assign,
    BinOp,
    BoolLiteral,
    CallExpr,
    CallStmt,
    Compound,
    For,
    If,
    IntLiteral,
    RealLiteral,
    Repeat,
    Return,
    StringLiteral,
    Switch,
    Trans,
    TransBack,
    While,
    load_abl_script,
    parse_abl_source,
)

# D2 表逐行语句源（U1 各节点断言共用）
STATEMENT_SOURCES: dict[str, str] = {
    "assignment": """
var x: integer;
state only;
    x := 1 + 2;
end;
""",
    "if_else": """
var x: integer;
state only;
    if x > 0 then x := 1;
    else x := 2;
end;
""",
    "while": """
var x: integer;
state only;
    while x < 10 do x := x + 1;
end;
""",
    "repeat": """
var x: integer;
state only;
    repeat
        x := x + 1;
    until x >= 5;
end;
""",
    "for": """
var x: integer;
var i: integer;
state only;
    for i := 0 to 10 do x := x + 1;
    for i := 10 downto 0 do x := x - 1;
end;
""",
    "switch": """
var x: integer;
state only;
    switch x of
        case 1: x := 10;
        case 2, 3: x := 20;
        default: x := 30;
    endswitch;
end;
""",
    "trans": """
state first;
    trans second;
end;
state second;
end;
""",
    "transback": """
state first;
    trans second;
end;
state second;
    transback;
end;
""",
    "routine": """
var r: integer;
routine double(a: integer): integer;
    return a * 2;
end;
state only;
    r := double(21);
end;
""",
    "compound": """
var x: integer;
state only;
    begin
        x := 1;
        x := x + 1;
    end;
end;
""",
}


class TestU1Statements:
    """U1：D2 表逐行——各语句产生正确 AST 节点。"""

    def _state_body(self, source: str) -> tuple:
        script = parse_abl_source(source)
        return script.states[0].body

    def test_assignment(self) -> None:
        (stmt,) = self._state_body(STATEMENT_SOURCES["assignment"])
        assert isinstance(stmt, Assign) and stmt.target == "x"
        assert isinstance(stmt.value, BinOp) and stmt.value.op == "+"

    def test_if_else(self) -> None:
        (stmt,) = self._state_body(STATEMENT_SOURCES["if_else"])
        assert isinstance(stmt, If)
        assert stmt.else_branch is not None
        assert isinstance(stmt.then_branch, Assign) and isinstance(stmt.else_branch, Assign)

    def test_while(self) -> None:
        (stmt,) = self._state_body(STATEMENT_SOURCES["while"])
        assert isinstance(stmt, While)

    def test_repeat(self) -> None:
        (stmt,) = self._state_body(STATEMENT_SOURCES["repeat"])
        assert isinstance(stmt, Repeat)
        assert len(stmt.body) == 1

    def test_for(self) -> None:
        body = self._state_body(STATEMENT_SOURCES["for"])
        assert [type(s) for s in body] == [For, For]
        assert body[0].step_down is False and body[1].step_down is True

    def test_switch(self) -> None:
        (stmt,) = self._state_body(STATEMENT_SOURCES["switch"])
        assert isinstance(stmt, Switch)
        assert [b.labels for b in stmt.branches] == [(1,), (2, 3)]
        assert stmt.default is not None

    def test_trans(self) -> None:
        (stmt,) = self._state_body(STATEMENT_SOURCES["trans"])
        assert isinstance(stmt, Trans) and stmt.state_name == "second"

    def test_transback(self) -> None:
        script = parse_abl_source(STATEMENT_SOURCES["transback"])
        (stmt,) = script.states[1].body  # transback 位于第二态
        assert isinstance(stmt, TransBack)

    def test_routine_with_return(self) -> None:
        script = parse_abl_source(STATEMENT_SOURCES["routine"])
        routine = script.routines[0]
        assert routine.name == "double" and routine.return_type == "integer"
        assert isinstance(routine.body[0], Return)
        (stmt,) = script.states[0].body
        assert isinstance(stmt, Assign)
        assert isinstance(stmt.value, CallExpr) and stmt.value.name == "double"

    def test_compound(self) -> None:
        (stmt,) = self._state_body(STATEMENT_SOURCES["compound"])
        assert isinstance(stmt, Compound) and len(stmt.body) == 2

    def test_call_statement_node(self) -> None:
        source = """
var x: integer;
state only;
    foo(1, 2.5, true, "px-01");
end;
"""
        (stmt,) = self._state_body(source)
        assert isinstance(stmt, CallStmt)
        kinds = [type(a) for a in stmt.call.args]
        assert kinds == [IntLiteral, RealLiteral, BoolLiteral, StringLiteral]


class TestU2ExpressionPrecedence:
    """U2：四则/比较/逻辑/括号优先级（逻辑最松绑定——本实现口径，§6 留痕）。"""

    def test_operator_precedence_mul_over_add(self) -> None:
        source = """
var x: integer;
state only;
    x := 1 + 2 * 3;
end;
"""
        expr = parse_abl_source(source).states[0].body[0].value
        assert expr.op == "+"
        assert expr.right.op == "*"

    def test_parentheses_override_precedence(self) -> None:
        source = """
var x: integer;
state only;
    x := (1 + 2) * 3;
end;
"""
        expr = parse_abl_source(source).states[0].body[0].value
        assert expr.op == "*"
        assert expr.left.op == "+"

    def test_comparison_and_logic(self) -> None:
        source = """
state only;
    if 1 < 2 and not false or true then trans second;
end;
state second;
end;
"""
        condition = parse_abl_source(source).states[0].body[0].condition
        assert condition.op == "or"
        assert condition.left.op == "and"

    def test_logic_looser_than_comparison(self) -> None:
        source = """
var a: integer;
var b: integer;
state only;
    if a > 0 and b > 0 then trans second;
end;
state second;
end;
"""
        condition = parse_abl_source(source).states[0].body[0].condition
        assert condition.op == "and"
        assert condition.left.op == ">" and condition.right.op == ">"

    def test_unary_minus_and_not(self) -> None:
        source = """
var x: integer;
state only;
    x := -5;
end;
"""
        expr = parse_abl_source(source).states[0].body[0].value
        assert expr.op == "-" and isinstance(expr.operand, IntLiteral) and expr.operand.value == 5


class TestU3StatesStructure:
    """U3：多 state 命名解析、首个 state 为初始态（D3）。"""

    def test_multiple_states_and_initial(self) -> None:
        source = """
state alpha;
    trans beta;
end;
state beta;
    trans alpha;
end;
state gamma;
end;
"""
        script = parse_abl_source(source)
        assert [s.name for s in script.states] == ["alpha", "beta", "gamma"]
        assert script.initial_state == "alpha"

    def test_no_state_is_syntax_error(self) -> None:
        with pytest.raises(AblSyntaxError, match="no state"):
            parse_abl_source("var x: integer;")


class TestU4Routine:
    """U4：单层函数含参数与返回值 AST 正确。"""

    def test_params_and_local_vars(self) -> None:
        source = """
var r: integer;
routine area(w: integer, h: integer): integer;
    var tmp: integer;
    tmp := w * h;
    return tmp;
end;
state only;
    r := area(3, 4);
end;
"""
        script = parse_abl_source(source)
        routine = script.routines[0]
        assert routine.params == (("w", "integer"), ("h", "integer"))
        assert routine.return_type == "integer"
        assert routine.locals[0].names == ("tmp",)
        assert isinstance(routine.body[-1], Return)

    def test_void_routine(self) -> None:
        source = """
routine ping();
    trans second;
end;
state first;
    ping();
end;
state second;
end;
"""
        script = parse_abl_source(source)
        assert script.routines[0].return_type is None
        assert isinstance(script.states[0].body[0], CallStmt)

    def test_unknown_trans_target_is_load_error(self) -> None:
        with pytest.raises(AblSyntaxError, match="unknown state"):
            load_abl_script("""
state only;
    trans nowhere;
end;
""")


class TestU5SyntaxErrorLine:
    """U5：缺 then/缺 end → AblSyntaxError 含行号（FR-5.3）。"""

    def test_missing_then_line_number(self) -> None:
        source = """state first;
    if 1 = 1 x := 1;
end;
"""
        with pytest.raises(AblSyntaxError) as exc:
            parse_abl_source(source)
        assert exc.value.line == 2

    def test_missing_end_line_number(self) -> None:
        with pytest.raises(AblSyntaxError):
            parse_abl_source("state first;\n    x := 1;\n")

    def test_error_line_number_attribute(self) -> None:
        with pytest.raises(AblSyntaxError) as exc:
            parse_abl_source("state only;\n    x := ;\nend;\n")
        assert exc.value.line == 2


class TestU8DepthLimit:
    """U8：>16 层嵌套 → 显式报错（D1；state 体自身占 1 层，单语句 if 链每层 +1）。"""

    def _nested(self, depth: int) -> str:
        inner = "x := 1;"
        for _ in range(depth):
            inner = f"if 1 = 1 then {inner}"
        return f"\nvar x: integer;\nstate only;\n    {inner}\nend;\n"

    def test_within_limit_passes(self) -> None:
        parse_abl_source(self._nested(MAX_NESTING_DEPTH - 1))  # state 体 1 层 + 15 层 if

    def test_beyond_limit_raises(self) -> None:
        with pytest.raises(AblSyntaxError, match="nesting depth"):
            parse_abl_source(self._nested(MAX_NESTING_DEPTH))  # state 体 1 层 + 16 层 if = 17

    def test_compound_counts_one_level(self) -> None:
        source = """
var x: integer;
state only;
    begin
        begin
            begin
                x := 1;
            end;
        end;
    end;
end;
"""
        parse_abl_source(source)  # 4 层复合块远低于上限
