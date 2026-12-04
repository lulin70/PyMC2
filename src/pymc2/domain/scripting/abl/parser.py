"""准 ABL 语法器（W8 S4，D1/D2）：Token 流 → AST（源文本直解释，无字节码）。

语句面对照（ablexec.h L189-221 → 本实现，D2 表逐行可审计）：
- assignment / compound（begin..end）✅
- ifStatement（含 else）✅
- while / repeat / for（数值区间步进）✅
- switch（整型分派，``case <n>:`` 分支 + 可选 default；原版 TKN_DEFAULT 处理被注释
  而本实现补齐 default——超集点在设计 §6 留痕）✅
- transStatement / transBackStatement ✅
- routineEntry/Exit：单层调用 + 局部变量（无嵌套栈帧全量，D1 深度限制 16）✅
- execField/execSubscripts（结构体/数组）❌ 远期（D2 明示）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pymc2.domain.scripting.abl.lexer import AblSyntaxError, Token, TokenKind, tokenize

if TYPE_CHECKING:
    from collections.abc import Sequence

MAX_NESTING_DEPTH = 16  # D1：嵌套深度限制（防栈爆炸；任务脚本实际不深递归）

_TYPE_NAMES: frozenset[str] = frozenset({"integer", "real", "boolean"})


# ------------------------------------------------------------------ AST 节点（表达式）


@dataclass(frozen=True)
class Expr:
    """表达式基类：行号随节点（运行时错误定位 FR-5.3）。"""

    line: int


@dataclass(frozen=True)
class IntLiteral(Expr):
    value: int


@dataclass(frozen=True)
class RealLiteral(Expr):
    value: float


@dataclass(frozen=True)
class StringLiteral(Expr):
    """字符串字面量（单位 id 实参；原版 C 参数类型对应）。"""

    value: str


@dataclass(frozen=True)
class BoolLiteral(Expr):
    value: bool


@dataclass(frozen=True)
class VarRef(Expr):
    name: str


@dataclass(frozen=True)
class UnaryOp(Expr):
    op: str  # "-" | "not"
    operand: Expr


@dataclass(frozen=True)
class BinOp(Expr):
    op: str  # + - * / = <> < > <= >= and or
    left: Expr
    right: Expr


@dataclass(frozen=True)
class CallExpr(Expr):
    name: str
    args: tuple[Expr, ...]


# ------------------------------------------------------------------ AST 节点（语句）


@dataclass(frozen=True)
class Stmt:
    """语句基类。"""

    line: int


@dataclass(frozen=True)
class Assign(Stmt):
    target: str
    value: Expr


@dataclass(frozen=True)
class Compound(Stmt):
    body: tuple[Stmt, ...]


@dataclass(frozen=True)
class If(Stmt):
    condition: Expr
    then_branch: Stmt
    else_branch: Stmt | None


@dataclass(frozen=True)
class While(Stmt):
    condition: Expr
    body: Stmt


@dataclass(frozen=True)
class Repeat(Stmt):
    body: tuple[Stmt, ...]
    condition: Expr


@dataclass(frozen=True)
class For(Stmt):
    var: str
    start: Expr
    stop: Expr
    step_down: bool
    body: Stmt


@dataclass(frozen=True)
class CaseBranch:
    """switch 单分支：一组整型标签 → 语句。"""

    labels: tuple[int, ...]
    body: Stmt
    line: int


@dataclass(frozen=True)
class Switch(Stmt):
    subject: Expr
    branches: tuple[CaseBranch, ...]
    default: Stmt | None


@dataclass(frozen=True)
class Trans(Stmt):
    state_name: str


@dataclass(frozen=True)
class TransBack(Stmt):
    pass


@dataclass(frozen=True)
class Return(Stmt):
    """return 语句（原版 ablscan.cpp 关键字表在册）：routine 内返回值并中止函数体。"""

    value: Expr | None


@dataclass(frozen=True)
class CallStmt(Stmt):
    call: CallExpr


# ------------------------------------------------------------------ AST 节点（声明/脚本）


@dataclass(frozen=True)
class VarDecl:
    """变量声明组：同名组共享类型（integer/real/boolean）。"""

    names: tuple[str, ...]
    type_name: str
    line: int


@dataclass(frozen=True)
class RoutineDef:
    """脚本内函数（单层调用语义，D2）：参数/返回类型 + 局部变量 + 函数体。"""

    name: str
    params: tuple[tuple[str, str], ...]  # (参数名, 类型名) 有序
    return_type: str | None
    locals: tuple[VarDecl, ...]
    body: tuple[Stmt, ...]
    line: int


@dataclass(frozen=True)
class StateDef:
    """FSM 状态体：每 tick 顺序执行（D3）。"""

    name: str
    body: tuple[Stmt, ...]
    line: int


@dataclass(frozen=True)
class AblScript:
    """准 ABL 脚本顶层：全局变量 + 函数表 + 状态表（首个 state 为初始态，D3）。"""

    globals: tuple[VarDecl, ...]
    routines: tuple[RoutineDef, ...]
    states: tuple[StateDef, ...]

    @property
    def initial_state(self) -> str:
        """初始态名（D3：第一个 state）。"""
        return self.states[0].name

    def state_index(self, name: str) -> int:
        """状态名 → 下标（未知状态显式报错）。"""
        for index, state in enumerate(self.states):
            if state.name == name:
                return index
        raise KeyError(f"unknown state: {name!r}")


# ------------------------------------------------------------------ 语法器


class Parser:
    """递归下降语法器：Token 流 → AblScript；嵌套深度 >16 显式报错（D1/U8）。"""

    def __init__(self, tokens: Sequence[Token]) -> None:
        self._tokens = list(tokens)
        self._pos = 0
        self._depth = 0

    # -- Token 流原语 --

    def _peek(self) -> Token:
        return self._tokens[self._pos]

    def _next(self) -> Token:
        token = self._tokens[self._pos]
        if token.kind is not TokenKind.EOF:
            self._pos += 1
        return token

    def _error(self, message: str, token: Token | None = None) -> AblSyntaxError:
        return AblSyntaxError(message, (token or self._peek()).line)

    def _match_symbol(self, *symbols: str) -> Token | None:
        token = self._peek()
        if token.kind is TokenKind.SYMBOL and token.value in symbols:
            return self._next()
        return None

    def _expect_symbol(self, symbol: str) -> Token:
        token = self._match_symbol(symbol)
        if token is None:
            raise self._error(f"expected {symbol!r}, found {self._peek().value!r}")
        return token

    def _match_keyword(self, *keywords: str) -> Token | None:
        token = self._peek()
        if token.kind is TokenKind.IDENT and token.value in keywords:
            return self._next()
        return None

    def _expect_keyword(self, keyword: str) -> Token:
        token = self._match_keyword(keyword)
        if token is None:
            raise self._error(f"expected {keyword!r}, found {self._peek().value!r}")
        return token

    def _expect_ident(self, what: str = "identifier") -> Token:
        token = self._peek()
        if token.kind is not TokenKind.IDENT or token.is_keyword:
            raise self._error(f"expected {what}, found {token.value!r}")
        return self._next()

    def _expect_type(self, what: str) -> str:
        """类型名（keyword：integer/real/boolean，U2 整实两型 + boolean）。"""
        token = self._peek()
        if token.kind is not TokenKind.IDENT or token.value not in _TYPE_NAMES:
            raise self._error(f"expected {what}, found {token.value!r}")
        return self._next().value

    def _skip_semicolons(self) -> None:
        while self._match_symbol(";"):
            pass

    # -- 深度守卫（D1/U8） --

    def _enter(self, line: int) -> None:
        self._depth += 1
        if self._depth > MAX_NESTING_DEPTH:
            raise AblSyntaxError(f"nesting depth exceeds limit {MAX_NESTING_DEPTH}", line)

    def _leave(self) -> None:
        self._depth -= 1

    # -- 顶层 --

    def parse_script(self) -> AblScript:
        globals_: list[VarDecl] = []
        routines: list[RoutineDef] = []
        states: list[StateDef] = []
        while True:
            self._skip_semicolons()
            if self._peek().kind is TokenKind.EOF:
                break
            token = self._peek()
            if not token.is_keyword:
                raise self._error(f"unexpected token {token.value!r} at top level")
            if token.value == "var":
                globals_.extend(self._parse_var_block())
            elif token.value == "routine":
                routines.append(self._parse_routine())
            elif token.value == "state":
                states.append(self._parse_state())
            else:
                raise self._error(f"unexpected keyword {token.value!r} at top level (var/routine/state)")
        if not states:
            first = self._tokens[0]
            raise AblSyntaxError("script has no state definition (FSM requires at least one state)", first.line)
        return AblScript(globals=tuple(globals_), routines=tuple(routines), states=tuple(states))

    # -- 声明 --

    def _parse_var_group(self, line: int) -> VarDecl:
        names = [self._expect_ident("variable name").value]
        while self._match_symbol(","):
            names.append(self._expect_ident("variable name").value)
        self._expect_symbol(":")
        type_name = self._expect_type("type name (integer/real/boolean)")
        self._expect_symbol(";")
        return VarDecl(names=tuple(names), type_name=type_name, line=line)

    def _parse_var_block(self) -> list[VarDecl]:
        self._expect_keyword("var")
        decls = [self._parse_var_group(self._peek().line)]
        # Pascal 惯例：var 后可跟多组 name:type;（blank/续行容错，U7）
        while self._peek().kind is TokenKind.IDENT and not self._peek().is_keyword:
            decls.append(self._parse_var_group(self._peek().line))
        return decls

    def _parse_routine(self) -> RoutineDef:
        head = self._expect_keyword("routine")
        name = self._expect_ident("routine name")
        self._expect_symbol("(")
        params: list[tuple[str, str]] = []
        while self._peek().kind is TokenKind.IDENT and not self._peek().is_keyword:
            param_name = self._next().value
            self._expect_symbol(":")
            param_type = self._expect_type("parameter type")
            params.append((param_name, param_type))
            if self._match_symbol(",") is None:
                break
        self._expect_symbol(")")
        return_type: str | None = None
        if self._match_symbol(":"):
            return_type = self._expect_type("return type")
        self._expect_symbol(";")
        locals_, body = self._parse_body(head.line)
        self._expect_keyword("end")
        self._skip_semicolons()
        return RoutineDef(
            name=name.value,
            params=tuple(params),
            return_type=return_type,
            locals=tuple(locals_),
            body=tuple(body),
            line=head.line,
        )

    def _parse_state(self) -> StateDef:
        head = self._expect_keyword("state")
        name = self._expect_ident("state name")
        self._expect_symbol(";")
        _, body = self._parse_body(head.line)
        self._expect_keyword("end")
        self._skip_semicolons()
        return StateDef(name=name.value, body=tuple(body), line=head.line)

    def _parse_body(self, line: int) -> tuple[list[VarDecl], list[Stmt]]:
        """函数/状态体：可选局部 var 组 + 语句序列（嵌套深度 +1）。"""
        self._enter(line)
        try:
            local_vars: list[VarDecl] = []
            while True:
                self._skip_semicolons()
                if self._match_keyword("var"):
                    local_vars.append(self._parse_var_group(self._peek().line))
                    continue
                break
            statements: list[Stmt] = []
            while True:
                self._skip_semicolons()
                token = self._peek()
                if token.kind is TokenKind.EOF:
                    raise self._error("unexpected end of script inside body", token)
                if token.is_keyword and token.value in ("end", "until"):
                    break  # end/until 由调用方消费（repeat 尾判）
                statements.append(self._parse_statement())
            return local_vars, statements
        finally:
            self._leave()

    # -- 语句 --

    def _parse_statement(self) -> Stmt:
        token = self._peek()
        if token.is_keyword:
            if token.value == "if":
                return self._parse_if()
            if token.value == "while":
                return self._parse_while()
            if token.value == "repeat":
                return self._parse_repeat()
            if token.value == "for":
                return self._parse_for()
            if token.value == "switch":
                return self._parse_switch()
            if token.value == "trans":
                return self._parse_trans()
            if token.value == "transback":
                head = self._next()
                self._skip_semicolons()
                return TransBack(line=head.line)
            if token.value == "return":
                head = self._next()
                value: Expr | None = None
                if not (
                    self._peek().kind is TokenKind.EOF
                    or (self._peek().kind is TokenKind.SYMBOL and self._peek().value == ";")
                ):
                    value = self._parse_expression()
                self._skip_semicolons()
                return Return(value=value, line=head.line)
            if token.value == "begin":
                return self._parse_compound()
            raise self._error(f"unexpected keyword {token.value!r} as statement")
        name_token = self._expect_ident("statement")
        if self._match_symbol(":="):
            value = self._parse_expression()
            self._skip_semicolons()
            return Assign(target=name_token.value, value=value, line=name_token.line)
        # 无 ":=" → 函数/宿主调用语句
        args: tuple[Expr, ...] = ()
        if self._match_symbol("("):
            if self._peek().value != ")":
                args = self._parse_arg_list()
            self._expect_symbol(")")
        self._skip_semicolons()
        call = CallExpr(name=name_token.value, args=args, line=name_token.line)
        return CallStmt(call=call, line=name_token.line)

    def _parse_compound(self) -> Stmt:
        head = self._expect_keyword("begin")
        self._enter(head.line)
        try:
            body: list[Stmt] = []
            while True:
                self._skip_semicolons()
                if self._match_keyword("end"):
                    break
                if self._peek().kind is TokenKind.EOF:
                    raise self._error("unexpected end of script inside begin block")
                body.append(self._parse_statement())
            self._skip_semicolons()
            return Compound(body=tuple(body), line=head.line)
        finally:
            self._leave()

    def _parse_if(self) -> Stmt:
        head = self._expect_keyword("if")
        self._enter(head.line)
        try:
            condition = self._parse_expression()
            self._expect_keyword("then")
            then_branch = self._parse_statement()
            else_branch: Stmt | None = None
            if self._match_keyword("else"):
                else_branch = self._parse_statement()
            return If(condition=condition, then_branch=then_branch, else_branch=else_branch, line=head.line)
        finally:
            self._leave()

    def _parse_while(self) -> Stmt:
        head = self._expect_keyword("while")
        self._enter(head.line)
        try:
            condition = self._parse_expression()
            self._expect_keyword("do")
            body = self._parse_statement()
            return While(condition=condition, body=body, line=head.line)
        finally:
            self._leave()

    def _parse_repeat(self) -> Stmt:
        head = self._expect_keyword("repeat")
        self._enter(head.line)
        try:
            body: list[Stmt] = []
            while True:
                self._skip_semicolons()
                if self._match_keyword("until"):
                    break
                if self._peek().kind is TokenKind.EOF:
                    raise self._error("unexpected end of script inside repeat body")
                body.append(self._parse_statement())
            condition = self._parse_expression()
            self._skip_semicolons()
            return Repeat(body=tuple(body), condition=condition, line=head.line)
        finally:
            self._leave()

    def _parse_for(self) -> Stmt:
        head = self._expect_keyword("for")
        self._enter(head.line)
        try:
            var_token = self._expect_ident("loop variable")
            self._expect_symbol(":=")
            start = self._parse_expression()
            step_token = self._match_keyword("to", "downto")
            if step_token is None:
                raise self._error("expected 'to' or 'downto' in for statement")
            stop = self._parse_expression()
            self._expect_keyword("do")
            body = self._parse_statement()
            return For(
                var=var_token.value,
                start=start,
                stop=stop,
                step_down=step_token.value == "downto",
                body=body,
                line=head.line,
            )
        finally:
            self._leave()

    def _parse_switch(self) -> Stmt:
        head = self._expect_keyword("switch")
        self._enter(head.line)
        try:
            subject = self._parse_expression()
            self._expect_keyword("of")
            branches: list[CaseBranch] = []
            default: Stmt | None = None
            while True:
                self._skip_semicolons()
                if self._match_keyword("endswitch"):
                    break
                if self._match_keyword("default"):
                    self._expect_symbol(":")
                    default = self._parse_statement()
                    continue
                branch_token = self._expect_keyword("case")
                labels = [self._parse_int_label()]
                while self._match_symbol(","):
                    labels.append(self._parse_int_label())
                self._expect_symbol(":")
                body = self._parse_statement()
                branches.append(CaseBranch(labels=tuple(labels), body=body, line=branch_token.line))
            self._skip_semicolons()
            return Switch(subject=subject, branches=tuple(branches), default=default, line=head.line)
        finally:
            self._leave()

    def _parse_int_label(self) -> int:
        token = self._peek()
        if token.kind is not TokenKind.INTEGER:
            raise self._error(f"case label must be an integer literal, found {token.value!r}")
        self._next()
        return int(token.value)

    def _parse_trans(self) -> Stmt:
        head = self._expect_keyword("trans")
        name = self._expect_ident("state name")
        self._skip_semicolons()
        return Trans(state_name=name.value, line=head.line)

    # -- 表达式（优先级：or < and < relational < additive < multiplicative < unary < factor）--
    # 注：逻辑运算取最松绑定（可读性优先于 Pascal 原序——`a > 0 and b > 0` 直读；
    # 偏离点设计 §6 留痕）。

    def _parse_expression(self) -> Expr:
        return self._parse_or()

    def _parse_or(self) -> Expr:
        expr = self._parse_and()
        while True:
            token = self._peek()
            if token.kind is TokenKind.IDENT and token.value == "or":
                self._next()
                expr = BinOp(op="or", left=expr, right=self._parse_and(), line=token.line)
            else:
                return expr

    def _parse_and(self) -> Expr:
        expr = self._parse_relational()
        while True:
            token = self._peek()
            if token.kind is TokenKind.IDENT and token.value == "and":
                self._next()
                expr = BinOp(op="and", left=expr, right=self._parse_relational(), line=token.line)
            else:
                return expr

    def _parse_relational(self) -> Expr:
        left = self._parse_simple_expression()
        token = self._peek()
        if token.kind is TokenKind.SYMBOL and token.value in ("=", "<>", "<", ">", "<=", ">="):
            self._next()
            right = self._parse_simple_expression()
            return BinOp(op=token.value, left=left, right=right, line=token.line)
        return left

    def _parse_simple_expression(self) -> Expr:
        token = self._peek()
        leading: UnaryOp | None = None
        if token.kind is TokenKind.SYMBOL and token.value in ("+", "-"):
            self._next()
            if token.value == "-":
                leading = UnaryOp(op="-", operand=IntLiteral(0, token.line), line=token.line)
        term = self._parse_term()
        expr = term if leading is None else UnaryOp(op="-", operand=term, line=token.line)
        while True:
            token = self._peek()
            op: str | None = None
            if token.kind is TokenKind.SYMBOL and token.value in ("+", "-"):
                op = token.value
            if op is None:
                return expr
            self._next()
            right = self._parse_term()
            expr = BinOp(op=op, left=expr, right=right, line=token.line)

    def _parse_term(self) -> Expr:
        expr = self._parse_factor()
        while True:
            token = self._peek()
            op: str | None = None
            if token.kind is TokenKind.SYMBOL and token.value in ("*", "/"):
                op = token.value
            if op is None:
                return expr
            self._next()
            right = self._parse_factor()
            expr = BinOp(op=op, left=expr, right=right, line=token.line)

    def _parse_factor(self) -> Expr:
        token = self._peek()
        if token.kind is TokenKind.INTEGER:
            self._next()
            return IntLiteral(value=int(token.value), line=token.line)
        if token.kind is TokenKind.REAL:
            self._next()
            return RealLiteral(value=float(token.value), line=token.line)
        if token.kind is TokenKind.STRING:
            self._next()
            return StringLiteral(value=token.value, line=token.line)
        if token.is_keyword and token.value in ("true", "false"):
            self._next()
            return BoolLiteral(value=token.value == "true", line=token.line)
        if token.kind is TokenKind.SYMBOL and token.value == "(":
            self._next()
            self._enter(token.line)
            try:
                inner = self._parse_expression()
            finally:
                self._leave()
            self._expect_symbol(")")
            return inner
        if token.kind is TokenKind.SYMBOL and token.value == "-":
            self._next()
            return UnaryOp(op="-", operand=self._parse_factor(), line=token.line)
        if token.is_keyword and token.value == "not":
            self._next()
            return UnaryOp(op="not", operand=self._parse_factor(), line=token.line)
        if token.kind is TokenKind.IDENT:
            self._next()
            if self._match_symbol("("):
                args: tuple[Expr, ...] = ()
                if self._peek().value != ")":
                    args = self._parse_arg_list()
                self._expect_symbol(")")
                return CallExpr(name=token.value, args=args, line=token.line)
            return VarRef(name=token.value, line=token.line)
        raise self._error(f"unexpected token {token.value!r} in expression")

    def _parse_arg_list(self) -> tuple[Expr, ...]:
        args = [self._parse_expression()]
        while self._match_symbol(","):
            args.append(self._parse_expression())
        return tuple(args)


def parse_abl_source(source: str) -> AblScript:
    """源文本 → AblScript（词法+语法，错误含行号，FR-5.3）。"""
    return Parser(tokenize(source)).parse_script()


def validate_trans_targets(script: AblScript) -> None:
    """语义校验（load 阶段）：trans/transback 目标态必须存在（未知状态加载期拦截）。"""
    state_names = {state.name for state in script.states}
    for state in script.states:
        _validate_statements(state.body, state_names, owner=state.name)


def _validate_statements(statements: Sequence[Stmt], state_names: set[str], *, owner: str) -> None:
    """语句树递归校验 trans 目标（变量/宿主函数解析留给运行期显式报错——单层调用口径）。"""
    for statement in statements:
        if isinstance(statement, Trans):
            if statement.state_name not in state_names:
                raise AblSyntaxError(
                    f"state {owner!r}: trans to unknown state {statement.state_name!r}", statement.line
                )
        elif isinstance(statement, Compound):
            _validate_statements(statement.body, state_names, owner=owner)
        elif isinstance(statement, If):
            _validate_statements([statement.then_branch], state_names, owner=owner)
            if statement.else_branch is not None:
                _validate_statements([statement.else_branch], state_names, owner=owner)
        elif isinstance(statement, (While, For)):
            _validate_statements([statement.body], state_names, owner=owner)
        elif isinstance(statement, Repeat):
            _validate_statements(statement.body, state_names, owner=owner)
        elif isinstance(statement, Switch):
            for branch in statement.branches:
                _validate_statements([branch.body], state_names, owner=owner)
            if statement.default is not None:
                _validate_statements([statement.default], state_names, owner=owner)


def load_abl_script(source: str) -> AblScript:
    """API 契约（设计 §3）：词法+语法+语义校验 → AblScript；错误含行号。"""
    script = parse_abl_source(source)
    validate_trans_targets(script)
    return script
