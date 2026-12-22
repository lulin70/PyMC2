"""C5 官方字体直源单测：.d3f 解析（D3DFontData1 pack(1) 直源）+ 官方字形
渲染（render_text ASCII 组装）+ pack.official_font 档位映射。

官方直源（Font3D.hpp:35-50；AgencyFB20.d3f 实证：sig D3F4 / size -23 GDI
负高 / weight 700 / textures 1 / font_height 28 / 尾部 128×128×4 BGRA 纹理）。
合成 .d3f fixture（struct 现场生成）零官方资产入库。"""

from __future__ import annotations

import struct
from pathlib import Path

import pygame

from pymc2.infrastructure.d3f_font import CHAR_RANGE, D3FFont, parse_d3f, render_text
from pymc2.infrastructure.mc2_assets import MC2AssetPack

_TEX_PX = 128


def _write_d3f(path: Path, *, height: int = 16, dw_size: int | None = None) -> None:
    """合成 .d3f（官方布局直构）：ASCII 33-63 每字 4px 宽 + 8×8 网格纹理。

    dw_size：D3DFontTexture.dwSize 槽位值（None = 65536 理论口径；官方实测
    256——语义未定，解析器不得以其为定位依据）。"""
    head = struct.pack("<I", 0x34463344) + b"TestFont".ljust(64, b"\0")
    head += struct.pack("<ibiiI", -16, 0, 700, 1, height)  # iSize/bItalic/iWeight/iTextureCount/dwFontHeight
    glyph_table = bytearray(256 * 6)
    for code in range(33, 127):  # 可打印 ASCII 全覆盖（含 A-Z）
        glyph_table[256 * 0 + code] = 0  # bTexture
        glyph_table[256 * 1 + code] = (code - 33) % 25 * 5  # bX（128px 图集内回绕）
        glyph_table[256 * 2 + code] = 0  # bY
        glyph_table[256 * 3 + code] = 4  # bW
        glyph_table[256 * 4 + code] = 1  # cA
        glyph_table[256 * 5 + code] = 0  # cC
    pixels = bytearray(_TEX_PX * _TEX_PX * 4)
    for i in range(_TEX_PX * 8):  # 前 8 行画白（字形可采样区）
        pixels[i * 4 + 3] = 255
    tail = struct.pack("<I", _TEX_PX * _TEX_PX * 4 if dw_size is None else dw_size)
    path.write_bytes(head + bytes(glyph_table) + tail + bytes(pixels))


def _pack_with_font(tmp_path: object) -> MC2AssetPack:
    """合成资产根（Assets/Graphics/agencyfb14/17/20.d3f 三档）：pack.official_font
    档位映射链可复现。"""
    graphics = tmp_path / "Assets" / "Graphics"  # type: ignore[union-attr]
    graphics.mkdir(parents=True)
    for name in ("agencyfb14.d3f", "agencyfb17.d3f", "agencyfb20.d3f"):
        _write_d3f(graphics / name)
    return MC2AssetPack(tmp_path, sprites={})  # type: ignore[arg-type]


class TestParseD3F:
    """parse_d3f：官方布局直源解析。"""

    def test_header_and_glyph_table(self, tmp_path: Path) -> None:
        """头部（face/height）+ 字形表（char33 x0 w4 A1）直源。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            path = tmp_path / "test.d3f"
            _write_d3f(path, height=16)
            font = parse_d3f(path)
            assert font is not None
            assert font.face == "TestFont" and font.height == 16
            glyph = font.glyphs[33]
            assert (glyph.x, glyph.y, glyph.w, glyph.a, glyph.c) == (0, 0, 4, 1, 0)
            assert font.texture.get_size() == (_TEX_PX, _TEX_PX)
        finally:
            pygame.quit()

    def test_bad_sig_and_truncated(self, tmp_path: Path) -> None:
        """坏签名/截断 → None（回退系统字体口径）。"""
        bad = tmp_path / "bad.d3f"
        bad.write_bytes(b"XXXX" + b"\0" * 200)
        assert parse_d3f(bad) is None
        assert parse_d3f(tmp_path / "missing.d3f") is None

    def test_char_range_documented(self) -> None:
        """有效域 33-256（FontInfo CharCount 直源——防手滑改动）。"""
        assert CHAR_RANGE == (33, 256)

    def test_official_dw_size_quirk(self, tmp_path: Path) -> None:
        """官方实测口径钉死：dwSize=256（≠65536）时仍按文件尾反推解析成功
        （总长 67161 = 1621 头表 + 4 + 65536，与 AgencyFB20/agencyfb17 同构）。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            path = tmp_path / "official.d3f"
            _write_d3f(path, height=28, dw_size=256)
            assert path.stat().st_size == 67161
            font = parse_d3f(path)
            assert font is not None
            assert font.face == "TestFont" and font.height == 28
            assert font.texture.get_size() == (_TEX_PX, _TEX_PX)
        finally:
            pygame.quit()


class TestRenderText:
    """render_text：官方字形 ASCII 组装。"""

    def test_ascii_assembly(self, tmp_path: Path) -> None:
        """ASCII 串组装：宽度 = Σ(a+w+c)，字形像素非空。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            path = tmp_path / "t.d3f"
            _write_d3f(path)
            font = parse_d3f(path)
            assert font is not None
            surface = render_text(font, "ABC")
            assert surface is not None
            expected = sum(font.glyphs[c].a + font.glyphs[c].w + font.glyphs[c].c for c in map(ord, "ABC"))
            assert surface.get_width() == expected
            assert any(surface.get_at((x, 2))[3] > 0 for x in range(surface.get_width()))
        finally:
            pygame.quit()

    def test_non_ascii_skipped(self, tmp_path: Path) -> None:
        """非 ASCII 跳过：纯 CJK → None（调用方回退系统字体）。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            path = tmp_path / "t.d3f"
            _write_d3f(path)
            font = parse_d3f(path)
            assert font is not None
            assert render_text(font, "机甲") is None
            assert render_text(font, "A甲B") is not None  # 混排：ASCII 段保留
        finally:
            pygame.quit()


class TestOfficialFont:
    """pack.official_font：档位映射 + 缓存。"""

    def test_size_buckets_and_cache(self, tmp_path: object) -> None:
        """14/17/20 档位（fit 注释 agency fb 直源语义）+ identity 缓存 + 缺文件 None。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            pack = _pack_with_font(tmp_path)
            first = pack.official_font(17)
            assert first is not None
            assert first is pack.official_font(17)
            assert pack.official_font(10) is not None  # ≤15 → 14 档
            assert pack.official_font(25) is not None  # ≥19 → 20 档
            empty = MC2AssetPack(tmp_path / "empty", sprites={})  # type: ignore[arg-type]
            (tmp_path / "empty").mkdir()  # type: ignore[union-attr]
            assert empty.official_font(17) is None  # 缺文件 → None 回退
        finally:
            pygame.quit()

    def test_d3f_type_roundtrip(self, tmp_path: object) -> None:
        """档位文件存在 → D3FFont 实例。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            pack = _pack_with_font(tmp_path)
            font = pack.official_font(17)
            assert isinstance(font, D3FFont)
        finally:
            pygame.quit()
