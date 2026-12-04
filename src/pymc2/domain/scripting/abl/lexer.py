"""准 ABL 词法器（W8 S4，D1）：源文本 → Token 流（mclib/ablscan.cpp 语义参照）。

词法面（对齐原版 ABL 语言）：
- 标识符/关键字（大小写不敏感，原版 ABL 关键字小写惯例）；
- 整数字面量 / 实数字面量（ABL_PARAM_INTEGER / REAL，ablexec.h L35-37 对齐）；
- 行注释 ``//``（空行/续行容错，U7）；
- 运算符与分隔符：``:=`` ``=`` ``<>`` ``<=`` ``>=`` ``<`` ``>`` ``+`` ``-`` ``*`` ``/``
  ``(`` ``)`` ``,`` ``;`` ``:``；
- 每个 Token 携带行号（FR-5.3 错误定位依据）。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto


class AblSyntaxError(ValueError):
    """准 ABL 脚本语法/词法错误（信息含行号，FR-5.3）。"""

    def __init__(self, message: str, line: int) -> None:
        super().__init__(f"ABL syntax error at line {line}: {message}")
        self.line = line


class AblRuntimeError(ValueError):
    """准 ABL 脚本运行时错误（信息含行号，FR-5.3）：未定义变量/宿主签名不符/
    循环超限/transback 无前态等。基模块集中定义（host/interpreter 共用，无内部环）。"""

    def __init__(self, message: str, line: int) -> None:
        super().__init__(f"ABL runtime error at line {line}: {message}")
        self.line = line


class TokenKind(Enum):
    """Token 分类：字面量 / 标识符 / 关键字 / 运算符 / 结束。"""

    IDENT = auto()
    INTEGER = auto()
    REAL = auto()
    STRING = auto()  # "..." 字符串字面量（单位 id 实参，P0 宿主函数 "c" 签名）
    SYMBOL = auto()  # 运算符/分隔符（原文存 value）
    EOF = auto()


KEYWORDS: frozenset[str] = frozenset(
    {
        "var",
        "integer",
        "real",
        "boolean",
        "routine",
        "state",
        "end",
        "begin",
        "if",
        "then",
        "else",
        "while",
        "do",
        "repeat",
        "until",
        "for",
        "to",
        "downto",
        "case",
        "switch",
        "of",
        "default",
        "endswitch",
        "trans",
        "transback",
        "return",
        "true",
        "false",
        "not",
        "and",
        "or",
    }
)


@dataclass(frozen=True)
class Token:
    """词法单元：kind + 原文 + 行号（1 起）。"""

    kind: TokenKind
    value: str
    line: int

    @property
    def is_keyword(self) -> bool:
        return self.kind is TokenKind.IDENT and self.value in KEYWORDS


_SYMBOLS: tuple[str, ...] = (
    ":=",
    "<>",
    "<=",
    ">=",
    "=",
    "<",
    ">",
    "+",
    "-",
    "*",
    "/",
    "(",
    ")",
    ",",
    ";",
    ":",
)


def tokenize(source: str) -> list[Token]:
    """源文本 → Token 列表（末尾恒追加 EOF）；行注释剥离，空白仅作分隔。"""
    tokens: list[Token] = []
    line = 1
    index = 0
    length = len(source)
    while index < length:
        char = source[index]
        if char == "\n":
            line += 1
            index += 1
            continue
        if char in " \t\r":
            index += 1
            continue
        if source.startswith("//", index):
            while index < length and source[index] != "\n":
                index += 1
            continue
        if char == '"':
            start_line = line
            index += 1
            start = index
            while index < length and source[index] not in ('"', "\n"):
                index += 1
            if index >= length or source[index] == "\n":
                raise AblSyntaxError("unterminated string literal", start_line)
            tokens.append(Token(TokenKind.STRING, source[start:index], start_line))
            index += 1  # 跳过收尾引号
            continue
        if char.isdigit() or (char == "." and index + 1 < length and source[index + 1].isdigit()):
            start = index
            is_real = False
            while index < length and source[index].isdigit():
                index += 1
            if index < length and source[index] == "." and index + 1 < length and source[index + 1].isdigit():
                is_real = True
                index += 1
                while index < length and source[index].isdigit():
                    index += 1
            text = source[start:index]
            kind = TokenKind.REAL if is_real else TokenKind.INTEGER
            tokens.append(Token(kind, text, line))
            continue
        if char.isalpha() or char == "_":
            start = index
            while index < length and (source[index].isalnum() or source[index] == "_"):
                index += 1
            tokens.append(Token(TokenKind.IDENT, source[start:index].lower(), line))
            continue
        matched = next((sym for sym in _SYMBOLS if source.startswith(sym, index)), None)
        if matched is None:
            raise AblSyntaxError(f"unexpected character {char!r}", line)
        tokens.append(Token(TokenKind.SYMBOL, matched, line))
        index += len(matched)
    tokens.append(Token(TokenKind.EOF, "", line))
    return tokens
