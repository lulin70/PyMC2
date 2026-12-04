"""准 ABL 解释器（W8 S4，D1/D3）：AST 直解释 + FSM 状态机（ablrtn.cpp L1140-1149 语义参照）。

FSM 语义（D3）：
- 顶层 states 多命名状态；每 tick 顺序执行当前 state 体；首个 state 为初始态；
- ``trans <state>`` 置迁移意图，**下一 tick 生效**（原版 transState 在 tick 边界迁移语义，
  U11）；``transback`` 返回迁移前态（无前态 → AblRuntimeError，对齐原版
  ABL_ERR_RUNTIME_NULL_PREVSTATE，ablxstmt.cpp L646-651）；
- 全局变量跨态跨帧存活；host 侧经 HostContext.script_globals 同一 dict 读写（FR-1.3）。

健壮性（FR-5.2/5.3）：嵌套深度 16（加载期，D1）；while/repeat/for 单 tick 迭代上限
LOOP_ITERATION_LIMIT（U17 防挂死）；所有运行时错误含行号，不崩调用方。

事件流：tick() 返回本帧事件（trans/transback + 动作类宿主函数调用，I3/I4 时序断言源）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pymc2.domain.scripting.abl.host import ACTION_EVENT_FUNCTIONS, AblHost, HostContext
from pymc2.domain.scripting.abl.lexer import AblRuntimeError
from pymc2.domain.scripting.abl.parser import (
    AblScript,
    Assign,
    BinOp,
    BoolLiteral,
    CallExpr,
    CallStmt,
    Compound,
    Expr,
    For,
    If,
    IntLiteral,
    RealLiteral,
    Repeat,
    Return,
    RoutineDef,
    Stmt,
    StringLiteral,
    Switch,
    Trans,
    TransBack,
    UnaryOp,
    VarRef,
    While,
)

if TYPE_CHECKING:
    from pymc2.services.battle_service import BattleService

LOOP_ITERATION_LIMIT = 10_000  # 单循环单 tick 迭代上限（U17 死循环防护）
MAX_STATE_STACK = 64  # transback 迁移历史上限（病态往返脚本防护）
AblValue = int | float | bool | str  # 表达式值域（含字符串字面量实参）
GlobalValue = int | float | bool  # 全局变量值域（JSON 可序列化，FR-5.1 存档口径）


@dataclass(slots=True)
class _RoutineFrame:
    """函数调用帧（D2 单层调用口径）：参数 + 局部变量；嵌套调用显式报错。"""

    locals: dict[str, AblValue]


class AblInterpreter:
    """准 ABL 解释器：FSM + AST 直解释（API 契约见设计 §3）。"""

    def __init__(
        self,
        script: AblScript,
        host: AblHost,
        globals: dict[str, GlobalValue] | None = None,  # noqa: A002 - 契约命名（设计 §3）
        context: HostContext | None = None,
    ) -> None:
        self.script = script
        self.host = host
        self.context = context if context is not None else HostContext()
        # 命名全局：外部注入 dict（可绑 CampaignState.mission_globals 实现存档恢复，FR-5.1）
        # 或复用 context 自带表；无论如何 context.script_globals 与 self.globals 同一对象
        # （宿主侧读写桥，U13）。
        self.globals: dict[str, GlobalValue] = dict(globals) if globals is not None else self.context.script_globals
        self.context.script_globals = self.globals
        # 声明全局初始化（已存值不覆盖——存档恢复路径 FR-5.1 提供旧值优先）。
        for decl in script.globals:
            for name in decl.names:
                if name not in self.globals:
                    self.globals[name] = _DEFAULT_BY_TYPE[decl.type_name]
        self.tick_count = 0
        self.current_state: str = script.initial_state
        self._pending_state: str | None = None
        self._state_stack: list[str] = []  # transback 历史（迁移前态）
        self._frame: _RoutineFrame | None = None
        self.events: list[str] = []
        self._fired_events: set[str] = set()  # 动作事件去重（幂等动作语义：对照表 = 首次生效帧）

    # ------------------------------------------------------------------ FSM 驱动

    def tick(self, battle: BattleService) -> list[str]:
        """每帧执行当前态；返回本帧事件（D3 tick 边界语义：trans 下一 tick 生效）。"""
        self.tick_count += 1
        self.context.tick_count = self.tick_count
        self.events = []
        state = self.script.states[self.script.state_index(self.current_state)]
        self._exec_statements(state.body, battle)
        if self._pending_state is not None:
            if len(self._state_stack) >= MAX_STATE_STACK:
                raise AblRuntimeError(f"state transition stack exceeds {MAX_STATE_STACK}", state.line)
            self._state_stack.append(self.current_state)
            self.current_state = self._pending_state
            self._pending_state = None
        return self.events

    @property
    def state_stack(self) -> tuple[str, ...]:
        """transback 迁移历史（观察用）。"""
        return tuple(self._state_stack)

    # ------------------------------------------------------------------ 语句执行

    def _exec_statements(self, statements: tuple[Stmt, ...] | list[Stmt], battle: BattleService | None) -> None:
        for statement in statements:
            self._exec_statement(statement, battle)

    def _exec_statement(self, statement: Stmt, battle: BattleService | None) -> None:
        if isinstance(statement, Assign):
            value = self._eval(statement.value, battle)
            self._store(statement.target, value, statement.line)
        elif isinstance(statement, Compound):
            self._exec_statements(statement.body, battle)
        elif isinstance(statement, If):
            if self._condition(statement.condition, battle):
                self._exec_statement(statement.then_branch, battle)
            elif statement.else_branch is not None:
                self._exec_statement(statement.else_branch, battle)
        elif isinstance(statement, While):
            iterations = 0
            while self._condition(statement.condition, battle):
                iterations += 1
                if iterations > LOOP_ITERATION_LIMIT:
                    raise AblRuntimeError(f"while loop exceeded {LOOP_ITERATION_LIMIT} iterations", statement.line)
                self._exec_statement(statement.body, battle)
        elif isinstance(statement, Repeat):
            iterations = 0
            while True:
                iterations += 1
                if iterations > LOOP_ITERATION_LIMIT:
                    raise AblRuntimeError(f"repeat loop exceeded {LOOP_ITERATION_LIMIT} iterations", statement.line)
                self._exec_statements(statement.body, battle)
                if self._condition(statement.condition, battle):
                    break
        elif isinstance(statement, For):
            self._exec_for(statement, battle)
        elif isinstance(statement, Switch):
            self._exec_switch(statement, battle)
        elif isinstance(statement, Trans):
            if statement.state_name not in (s.name for s in self.script.states):
                raise AblRuntimeError(f"trans to unknown state {statement.state_name!r}", statement.line)
            self._pending_state = statement.state_name
            self._record_event(f"trans:{statement.state_name}")
        elif isinstance(statement, TransBack):
            if not self._state_stack:
                raise AblRuntimeError("transback with no previous state", statement.line)
            target = self._state_stack.pop()
            self._pending_state = target
            self._record_event(f"transback:{target}")
        elif isinstance(statement, Return):
            self._exec_return(statement, battle)
        elif isinstance(statement, CallStmt):
            self._eval_call(statement.call, battle)
        else:  # pragma: no cover - AST 节点封闭集合
            raise AblRuntimeError(f"unhandled statement {type(statement).__name__}", statement.line)

    def _exec_return(self, statement: Return, battle: BattleService | None) -> None:
        """return 语句：写函数帧返回槽并中止函数体（routine 外显式报错）。"""
        if self._frame is None:
            raise AblRuntimeError("return outside routine body", statement.line)
        if statement.value is not None:
            self._frame.locals[_RETURN_VAR] = self._eval(statement.value, battle)
        raise _ReturnSignal()

    def _exec_for(self, statement: For, battle: BattleService | None) -> None:
        start = self._numeric(self._eval(statement.start, battle), statement.line)
        stop = self._numeric(self._eval(statement.stop, battle), statement.line)
        current = start
        iterations = 0
        ascending = not statement.step_down
        while (current <= stop) if ascending else (current >= stop):
            iterations += 1
            if iterations > LOOP_ITERATION_LIMIT:
                raise AblRuntimeError(f"for loop exceeded {LOOP_ITERATION_LIMIT} iterations", statement.line)
            self._store(statement.var, int(current), statement.line)
            self._exec_statement(statement.body, battle)
            current += 1 if ascending else -1

    def _exec_switch(self, statement: Switch, battle: BattleService | None) -> None:
        subject = self._eval(statement.subject, battle)
        if isinstance(subject, bool) or not isinstance(subject, int):
            raise AblRuntimeError("switch subject must be an integer", statement.line)
        for branch in statement.branches:
            if subject in branch.labels:
                self._exec_statement(branch.body, battle)
                return
        if statement.default is not None:
            self._exec_statement(statement.default, battle)

    # ------------------------------------------------------------------ 表达式求值

    def _eval(self, expr: Expr, battle: BattleService | None) -> AblValue:
        if isinstance(expr, IntLiteral):
            return expr.value
        if isinstance(expr, RealLiteral):
            return expr.value
        if isinstance(expr, StringLiteral):
            return expr.value
        if isinstance(expr, BoolLiteral):
            return expr.value
        if isinstance(expr, VarRef):
            return self._load(expr.name, expr.line)
        if isinstance(expr, UnaryOp):
            return self._eval_unary(expr, battle)
        if isinstance(expr, BinOp):
            return self._eval_binop(expr, battle)
        if isinstance(expr, CallExpr):
            return self._eval_call(expr, battle)
        raise AblRuntimeError(f"unhandled expression {type(expr).__name__}", expr.line)  # pragma: no cover

    def _eval_unary(self, expr: UnaryOp, battle: BattleService | None) -> AblValue:
        value = self._eval(expr.operand, battle)
        if expr.op == "not":
            if not isinstance(value, bool):
                raise AblRuntimeError(f"not operand must be boolean, got {type(value).__name__}", expr.line)
            return not value
        # "-" 一元取负
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AblRuntimeError(f"unary minus operand must be numeric, got {type(value).__name__}", expr.line)
        return -value

    def _eval_binop(self, expr: BinOp, battle: BattleService | None) -> AblValue:
        op = expr.op
        if op == "and" or op == "or":
            left = self._condition(expr.left, battle)
            right = self._condition(expr.right, battle)
            return (left and right) if op == "and" else (left or right)
        lhs = self._eval(expr.left, battle)
        rhs = self._eval(expr.right, battle)
        if op in ("=", "<>", "<", ">", "<=", ">="):
            return self._compare(op, lhs, rhs, expr.line)
        if op in ("+", "-", "*", "/"):
            return self._arith(op, lhs, rhs, expr.line)
        raise AblRuntimeError(f"unknown operator {op!r}", expr.line)  # pragma: no cover

    def _compare(self, op: str, left: AblValue, right: AblValue, line: int) -> bool:
        if isinstance(left, str) and isinstance(right, str):
            pass  # 字符串比较（单位 id 等值判定）
        elif isinstance(left, bool) != isinstance(right, bool):
            raise AblRuntimeError(f"type mismatch in comparison: {type(left).__name__} vs {type(right).__name__}", line)
        elif not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            raise AblRuntimeError(f"comparison operands must be numeric or string, got {type(left).__name__}", line)
        if op == "=":
            return left == right
        if op == "<>":
            return left != right
        if op == "<":
            return left < right  # type: ignore[operator]
        if op == ">":
            return left > right  # type: ignore[operator]
        if op == "<=":
            return left <= right  # type: ignore[operator]
        return left >= right  # type: ignore[operator]

    def _arith(self, op: str, left: AblValue, right: AblValue, line: int) -> AblValue:
        if isinstance(left, bool) or isinstance(right, bool):
            raise AblRuntimeError("arithmetic operands must be numeric", line)
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            raise AblRuntimeError(
                f"arithmetic operands must be numeric, got {type(left).__name__}/{type(right).__name__}", line
            )
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        # "/" Pascal 语义：恒实除
        if right == 0:
            raise AblRuntimeError("division by zero", line)
        return left / right

    def _condition(self, expr: Expr, battle: BattleService | None) -> bool:
        value = self._eval(expr, battle)
        if not isinstance(value, bool):
            raise AblRuntimeError(f"condition must be boolean, got {type(value).__name__}", expr.line)
        return value

    def _numeric(self, value: AblValue, line: int) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AblRuntimeError(f"numeric value expected, got {type(value).__name__}", line)
        return float(value)

    # ------------------------------------------------------------------ 符号表

    def _load(self, name: str, line: int) -> AblValue:
        if self._frame is not None and name in self._frame.locals:
            return self._frame.locals[name]
        if name in self.globals:
            return self.globals[name]
        raise AblRuntimeError(f"undefined variable {name!r}", line)

    def _store(self, name: str, value: AblValue, line: int) -> None:
        if isinstance(value, str):
            raise AblRuntimeError("cannot assign a string to a variable (unit ids are call arguments only)", line)
        if self._frame is not None and name in self._frame.locals:
            self._frame.locals[name] = value
            return
        if name in self.globals:
            self.globals[name] = value
            return
        raise AblRuntimeError(f"assignment to undeclared variable {name!r}", line)

    # ------------------------------------------------------------------ 函数调用

    def _eval_call(self, call: CallExpr, battle: BattleService | None) -> AblValue:
        args = tuple(self._eval(arg, battle) for arg in call.args)
        routine = next((r for r in self.script.routines if r.name == call.name), None)
        if routine is not None:
            return self._call_routine(routine, args, call.line, battle)
        result = self.host.call(battle, call.name, args, call.line)
        if call.name in ACTION_EVENT_FUNCTIONS:
            self._record_event(f"{call.name}:{':'.join(str(a) for a in args)}")
        return result

    def _record_event(self, event: str) -> None:
        """事件记录：按事件串全局去重（重复幂等调用/重复迁移只记首次生效帧，
        I3/I4 对照表口径；迁移本身不受去重影响）。"""
        if event not in self._fired_events:
            self._fired_events.add(event)
            self.events.append(event)

    def _call_routine(
        self, routine: RoutineDef, args: tuple[AblValue, ...], line: int, battle: BattleService | None
    ) -> AblValue:
        """脚本内函数（D2 单层调用）：嵌套调用显式报错；局部变量不污染全局（U14）。"""
        if self._frame is not None:
            raise AblRuntimeError(f"nested routine call {routine.name!r} not supported (single-level subset)", line)
        if len(args) != len(routine.params):
            raise AblRuntimeError(f"{routine.name}() expects {len(routine.params)} args, got {len(args)}", line)
        frame = _RoutineFrame(locals={name: value for (name, _type), value in zip(routine.params, args, strict=True)})
        for decl in routine.locals:
            for name in decl.names:
                frame.locals[name] = _DEFAULT_BY_TYPE[decl.type_name]
        self._frame = frame
        try:
            self._exec_statements(routine.body, battle)
        except _ReturnSignal:
            pass
        finally:
            self._frame = None
        return frame.locals.get(_RETURN_VAR, _DEFAULT_BY_TYPE[routine.return_type or "integer"])


_RETURN_VAR = "__return"
_DEFAULT_BY_TYPE: dict[str, GlobalValue] = {"integer": 0, "real": 0.0, "boolean": False}


class _ReturnSignal(Exception):
    """return 语句的函数体中止信号（内部控制流，不外泄）。"""
