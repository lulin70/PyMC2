"""H1 官方 UI 位图单测（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H1）。

fit 解析扩展（Button 段/TabRects/HelpCaption-Desc）——合成 fit 文本 + 合成图集
（CI 无资产可跑）；blip 位图入口与渲染回退链。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import (
    ButtonLayout,
    _build_button_layout,
    parse_fit_sections,
)

FIT_TEXT = """
[ControlButtons]
l ButtonCount = 2

[Button0]
l ID = 0
l XLocation = 884
l YLocation = 595
l Width = 64
l Height = 40
l HelpCaption = 30063
l HelpDesc = 30064
st FileName = "MCUI_High4"
l UNormal = 0
l VNormal = 0
l UWidth = 64
l VHeight = 40

[Static0]
l XLocation = 0
l YLocation = 505
l Width = 32
l Height = 32
st FileName = "MCUI_Tray1"
l UNormal = 0
l VNormal = 0
l UWidth = 32
l VHeight = 32

[TabRect0]
l XLocation = 5
l YLocation = 505
l Width = 41
l Height = 34

[TabRect1]
l XLocation = 80
l YLocation = 505
l Width = 41
l Height = 34

[TabRect2]
l XLocation = 155
l YLocation = 505
l Width = 41
l Height = 34

[HelpText]
l HelpTextLeft = 250
l HelpTextBottom = 601

[ResourcePoints]
l RPTextLeft = 9
l RPTextTop = 746
"""


def _sheets() -> dict[str, pygame.Surface]:
    sheet = pygame.Surface((128, 64))
    sheet.fill((10, 20, 30), pygame.Rect(0, 0, 64, 40))  # 按钮 UV 域
    sheet.fill((40, 50, 60), pygame.Rect(0, 0, 32, 32))  # 托盘 UV 域
    return {"mcui_high4": sheet, "mcui_tray1": sheet}


class TestFitParseExtension:
    @pytest.fixture()
    def layout(self) -> ButtonLayout:
        pygame.init()
        return _build_button_layout(parse_fit_sections(FIT_TEXT), _sheets())

    def test_button_pieces_appended(self, layout: ButtonLayout) -> None:
        names = [piece.name for piece in layout.pieces]
        assert names == ["Static0", "Button0"]  # Static + Button 统一进 pieces
        assert layout.pieces[1].dest == (884, 595)  # 官方坐标直源
        assert layout.pieces[1].surface.get_size() == (64, 40)

    def test_button_helps_aligned(self, layout: ButtonLayout) -> None:
        assert layout.button_helps == ((30063, 30064),)  # 官方 HelpCaption/Desc id（H5 消费）

    def test_tab_rects_parsed(self, layout: ButtonLayout) -> None:
        assert layout.tab_rects == ((5, 505, 41, 34), (80, 505, 41, 34), (155, 505, 41, 34))

    def test_missing_help_defaults(self) -> None:
        fit = FIT_TEXT.replace("l HelpCaption = 30063", "//").replace("l HelpDesc = 30064", "//")
        layout = _build_button_layout(parse_fit_sections(fit), _sheets())
        assert layout.button_helps == ((-1, -1),)  # 缺 HelpCaption/Desc → 占位对齐

    def test_bad_button_skipped_with_placeholder(self) -> None:
        fit = FIT_TEXT.replace('st FileName = "MCUI_High4"', 'st FileName = "ghost"')
        layout = _build_button_layout(parse_fit_sections(fit), _sheets())
        assert [piece.name for piece in layout.pieces] == ["Static0"]  # 图集未命中跳过
        assert layout.button_helps == ((-1, -1),)  # 占位对齐 pieces 语义保持

    def test_default_fields_backward_compatible(self) -> None:
        piece_surface = pygame.Surface((4, 4))
        layout = ButtonLayout(
            pieces=(),
            canvas_origin=(0, 0),
            canvas_size=(1, 1),
            rp_text_pos=None,
            help_text_pos=None,
            dropteam_origin=None,
            dropteam_stride=160,
            compalette_top_pos=None,
        )
        assert layout.button_helps == () and layout.tab_rects == ()  # 新字段缺省（存量构造零改动）
        del piece_surface
