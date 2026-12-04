"""准 ABL 词法器单测（W8 U2 字面量/U5 词法错误行号/U7 注释容错；ablscan.cpp 语义参照）。"""

from __future__ import annotations

import pytest

from pymc2.domain.scripting.abl.lexer import AblSyntaxError, TokenKind, tokenize


class TestU2Literals:
    """U2：整实两型字面量（ABL_PARAM_INTEGER/REAL 对齐）+ 符号切分。"""

    def test_int_and_real_literals(self) -> None:
        tokens = tokenize("1 2.5")
        assert tokens[0].kind is TokenKind.INTEGER and tokens[0].value == "1"
        assert tokens[1].kind is TokenKind.REAL and tokens[1].value == "2.5"

    def test_leading_dot_real(self) -> None:
        tokens = tokenize(".5")
        assert tokens[0].kind is TokenKind.REAL and tokens[0].value == ".5"

    def test_string_literal(self) -> None:
        tokens = tokenize('"px-01"')
        assert tokens[0].kind is TokenKind.STRING and tokens[0].value == "px-01"

    def test_assignment_operator_not_split(self) -> None:
        tokens = tokenize("x := 1")
        assert tokens[1].kind is TokenKind.SYMBOL and tokens[1].value == ":="

    def test_identifiers_lowercased(self) -> None:
        tokens = tokenize("IF X THEN")
        assert [t.value for t in tokens if t.kind is not TokenKind.EOF] == ["if", "x", "then"]


class TestU5LexerErrorLine:
    """U5：未知字符 → AblSyntaxError 含行号（FR-5.3）。"""

    def test_unexpected_character_line_number(self) -> None:
        with pytest.raises(AblSyntaxError) as exc:
            tokenize("var x: integer;\nvar y: @;\n")
        assert exc.value.line == 2

    def test_unterminated_string(self) -> None:
        with pytest.raises(AblSyntaxError, match="unterminated string"):
            tokenize('state s;\n  x := "oops;\nend;')


class TestU7CommentsAndBlanks:
    """U7：行注释/空行/续行容错。"""

    def test_line_comments_and_blank_lines(self) -> None:
        tokens = tokenize("// 头部\nvar x: integer;\n\n// 段间\nx := 1; // 行尾\n")
        assert [t.value for t in tokens if t.kind is not TokenKind.EOF] == [
            "var",
            "x",
            ":",
            "integer",
            ";",
            "x",
            ":=",
            "1",
            ";",
        ]

    def test_empty_source_yields_eof(self) -> None:
        tokens = tokenize("")
        assert len(tokens) == 1 and tokens[0].kind is TokenKind.EOF

    def test_line_numbers_count_newlines(self) -> None:
        tokens = tokenize("a\n\nb")
        assert tokens[0].line == 1 and tokens[-2].line == 3
