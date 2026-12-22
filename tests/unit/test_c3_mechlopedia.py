"""C3 百科位图化单测：官方 fit 解析（mcl_en.fit 主屏 + Rect0 列表区）+
draw_mechlopedia 双路径（官方铺底列表/体卡叠加 / 程序化回退逐字节不变）。

官方直源（Mechlopedia.cpp:55 mcl_en.fit 入口 + :67 listBox.init(rects[0])——
fit 注释「subheading list box」实证 (25,268) 240×243）。合成 fit fixture
（官方块结构简化版）零官方资产入库。"""

from __future__ import annotations

import pygame

from pymc2.domain.entities.mech import Faction, Mech
from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.presentation.mechlopedia import MechlopediaState, draw_mechlopedia

_FIXTURE_FIT = """FITini

[Rect0]
l XLocation = 25
l YLocation = 268
l Width = 240
l Height = 243

[Static0]
l XLocation = 0
l YLocation = 0
l Width = 256
l Height = 128
l UNormal = 0
l VNormal = 0
l UWidth = 256
l VHeight = 128
st FileName = "mcl_en_1"

[Button0]
l XLocation = 600
l YLocation = 500
l Width = 64
l Height = 24
st FileName = "mcl_en_2"
"""


def _pack_with_pedia(tmp_path: object) -> MC2AssetPack:
    """合成 mini 资产根（fit fixture + 自造 TGA 面）：官方解析链可复现。

    调用方须已 pygame.init()（Surface 生命周期随 display 会话——quit 后失效）。"""
    art = tmp_path / "Data" / "Art"  # type: ignore[union-attr]
    art.mkdir(parents=True)
    (art / "mcl_en.fit").write_text(_FIXTURE_FIT, encoding="utf-8")
    sprites = {
        "mcl_en_1": pygame.Surface((256, 256), pygame.SRCALPHA),
        "mcl_en_2": pygame.Surface((64, 24), pygame.SRCALPHA),
    }
    return MC2AssetPack(tmp_path, sprites=sprites)  # type: ignore[arg-type]


def _state_with_mech() -> MechlopediaState:
    mech = Mech("px-01", Faction.PLAYER, 0.0, 0.0)
    return MechlopediaState([mech])


class TestMechlopediaBitmap:
    """mechlopedia_layout / mechlopedia_list_rect 解析 + 双路径绘制。"""

    def test_layout_and_list_rect(self, tmp_path: object) -> None:
        """主屏 pieces（Static+Button 双前缀）+ Rect0 直源 (25,268) 240×243。"""
        pygame.init()
        try:
            pack = _pack_with_pedia(tmp_path)
            layout = pack.mechlopedia_layout
            assert layout is not None and len(layout.pieces) == 2
            rect = pack.mechlopedia_list_rect
            assert rect is not None and rect == pygame.Rect(25, 268, 240, 243)
        finally:
            pygame.quit()

    def test_bitmap_path_draws(self, tmp_path: object) -> None:
        """layout/list_rect 齐 → 黑底铺底路径（非程序化深蓝底）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            pack = _pack_with_pedia(tmp_path)
            draw_mechlopedia(surface, _state_with_mech(), pack.mechlopedia_layout, pack.mechlopedia_list_rect)
            assert surface.get_at((2, 2))[:3] == (0, 0, 0)
        finally:
            pygame.quit()

    def test_none_fallback_procedural(self) -> None:
        """任一件缺失 → 程序化回退：深蓝底 (8,12,18)（现状逐字节不变）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            draw_mechlopedia(surface, _state_with_mech())
            assert surface.get_at((2, 2))[:3] == (8, 12, 18)
        finally:
            pygame.quit()
