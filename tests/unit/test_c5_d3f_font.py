"""C5/波1 官方字体直源单测：.d3f 双格式解析（Font3D.hpp 直源）+ 官方字形
渲染 + pack.official_font 档位映射。

官方直源（Font3D.hpp:17-56；实证：AgencyFB20.d3f 新格式 sig D3F4 /
iTextureCount 1 / dwSize=256 = 纹理边长 / 尾部 256²×1 字节 alpha 掩码
（bX max 254、bY max 196 > 127 → 128×128 装不下）；Impact11.d3f 旧格式
sig D3DF / 5136 头表 / 256×256 掩码）。合成 .d3f fixture（struct 现场
生成）零官方资产入库；真资产定向测试 skipif 门控（CI 无资产跳过）。"""

from __future__ import annotations

import os
import struct
from pathlib import Path

import pygame
import pytest

from pymc2.infrastructure.d3f_font import CHAR_RANGE, D3FFont, OfficialFontAdapter, parse_d3f, render_text
from pymc2.infrastructure.mc2_assets import MC2AssetPack

_EDGE = 128  # 缺省合成纹理边长（Arial Narrow 18009 实证口径）


def _write_d3f(path: Path, *, height: int = 16, edge: int = _EDGE, tex_count: int = 1) -> None:
    """合成新格式 .d3f（官方布局直构）：ASCII 33-126 每字 4px 宽 + tex_count
    个边长 edge 的 1 字节掩码块。多纹理：code < 80 → 块 0，否则块 1。"""
    head = struct.pack("<I", 0x34463344) + b"TestFont".ljust(64, b"\0")
    head += struct.pack("<ibiiI", -16, 0, 700, tex_count, height)  # iSize/bItalic/iWeight/iTextureCount/dwFontHeight
    table = bytearray(256 * 6)
    for code in range(33, 127):  # 可打印 ASCII 全覆盖（含 A-Z）
        table[256 * 0 + code] = 0 if code < 80 else tex_count - 1  # bTexture
        per = (edge - 8) // 5  # 每行可容字数（图集内回绕）
        table[256 * 1 + code] = (code - 33) % per * 5  # bX
        table[256 * 2 + code] = 0  # bY
        table[256 * 3 + code] = 4  # bW
        table[256 * 4 + code] = 1  # cA
        table[256 * 5 + code] = 0  # cC
    blocks = b""
    for _ in range(tex_count):
        mask = bytearray(edge * edge)
        for row in range(8):  # 前 8 行画满（字形可采样区）
            mask[row * edge : row * edge + edge] = b"\xc0" * edge
        blocks += struct.pack("<I", edge) + bytes(mask)  # dwSize = 边长直源
    path.write_bytes(head + bytes(table) + blocks)


def _write_d3f_old(path: Path, *, height: int = 16, tex_w: int = 128) -> None:
    """合成旧格式 .d3f（D3DFontData 直构）：DWORD 表 + 1 字节掩码单纹理。"""
    head = struct.pack("<IIII", 0x46443344, tex_w, height, tex_w)

    def _slot(code: int, default: int, scale: int = 4) -> int:
        return (code - 33) % 30 * scale if 33 <= code < 127 else default

    table = bytearray()
    table += struct.pack("<256I", *(_slot(c, 0) for c in range(256)))  # dwX
    table += struct.pack("<256I", *(0 for _ in range(256)))  # dwY
    table += struct.pack("<256I", *(_slot(c, 0, 1) for c in range(256)))  # dwWidths
    table += struct.pack("<256i", *(_slot(c, 0, 1) for c in range(256)))  # nA
    table += struct.pack("<256i", *(0 for _ in range(256)))  # nC
    mask = bytearray(tex_w * tex_w)
    for row in range(8):
        mask[row * tex_w : row * tex_w + tex_w] = b"\xc0" * tex_w
    path.write_bytes(head + bytes(table) + bytes(mask))


def _pack_with_font(tmp_path: object) -> MC2AssetPack:
    """合成资产根（Assets/Graphics/agencyfb14/17/20.d3f 三档）：pack.official_font
    档位映射链可复现。"""
    graphics = tmp_path / "Assets" / "Graphics"  # type: ignore[union-attr]
    graphics.mkdir(parents=True)
    for name in ("agencyfb14.d3f", "agencyfb17.d3f", "agencyfb20.d3f"):
        _write_d3f(graphics / name)
    return MC2AssetPack(tmp_path, sprites={})  # type: ignore[arg-type]


class TestParseD3F:
    """parse_d3f：双格式官方布局直源解析。"""

    def test_header_and_glyph_table(self, tmp_path: Path) -> None:
        """新格式：头部（face/height）+ 字形表（char33 x0 w4 a1）+ 掩码面。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            path = tmp_path / "test.d3f"
            _write_d3f(path, height=16)
            font = parse_d3f(path)
            assert font is not None
            assert font.face == "TestFont" and font.height == 16
            glyph = font.glyphs[33]
            assert (glyph.x, glyph.y, glyph.w, glyph.a, glyph.c, glyph.tex) == (0, 0, 4, 1, 0, 0)
            assert font.textures[0].get_size() == (_EDGE, _EDGE)
        finally:
            pygame.quit()

    def test_old_format(self, tmp_path: Path) -> None:
        """旧格式（D3DF）：5136 头表 + 单掩码解析（Impact11/LucidaConsol7 同构）。"""
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            path = tmp_path / "old.d3f"
            _write_d3f_old(path, height=16)
            font = parse_d3f(path)
            assert font is not None
            assert font.height == 16 and font.face == ""
            assert font.textures[0].get_size() == (128, 128)
            glyph = font.glyphs[65]  # 'A'
            assert (glyph.x, glyph.y, glyph.w, glyph.a, glyph.c) == (
                (65 - 33) % 30 * 4,
                0,
                (65 - 33) % 30,
                (65 - 33) % 30,
                0,
            )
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

    def test_official_dw_size_semantics(self, tmp_path: Path) -> None:
        """dwSize = 纹理边长官方语义钉死：edge=256 → 总长 67161 = 1621 + 4
        + 256²（与 AgencyFB20/agencyfb17 同构；bX/bY 容纳 254/196 实证）。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            path = tmp_path / "official.d3f"
            _write_d3f(path, height=28, edge=256)
            assert path.stat().st_size == 67161
            font = parse_d3f(path)
            assert font is not None
            assert font.face == "TestFont" and font.height == 28
            assert font.textures[0].get_size() == (256, 256)
        finally:
            pygame.quit()

    def test_multi_texture_blocks(self, tmp_path: Path) -> None:
        """多纹理块遍历：texCount=2 → 两块顺序解析 + bTexture 选块（Font3D
        D3DFontData1 bTexture[256] 直源语义；官方库未实证全 1——结构留痕）。"""
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            path = tmp_path / "multi.d3f"
            _write_d3f(path, tex_count=2)
            font = parse_d3f(path)
            assert font is not None
            assert len(font.textures) == 2
            assert font.glyphs[33].tex == 0  # '!'
            assert font.glyphs[80].tex == 1  # 'P' ≥ 80 → 块 1
            assert all(t.get_size() == (_EDGE, _EDGE) for t in font.textures)
        finally:
            pygame.quit()


class TestRenderText:
    """render_text：官方字形 ASCII 组装（单色掩码 + 调用时着色）。"""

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

    def test_color_tint(self, tmp_path: Path) -> None:
        """着色语义：color=(220,160,40) → RGB 通道着色、alpha 保持掩码。"""
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            path = tmp_path / "t.d3f"
            _write_d3f(path)
            font = parse_d3f(path)
            assert font is not None
            surface = render_text(font, "A", color=(220, 160, 40))
            assert surface is not None
            px = next(surface.get_at((x, 2)) for x in range(surface.get_width()) if surface.get_at((x, 2))[3] > 0)
            assert (px[0], px[1], px[2]) == (220, 160, 40)
            white = render_text(font, "A")
            assert white is not None
            px_w = next(white.get_at((x, 2)) for x in range(white.get_width()) if white.get_at((x, 2))[3] > 0)
            assert (px_w[0], px_w[1], px_w[2]) == (255, 255, 255)  # 缺省白（load_screen 口径）
        finally:
            pygame.quit()

    def test_non_ascii_skipped(self, tmp_path: Path) -> None:
        """波2 DBCS 整条消息语义：含 CJK → 整串 None（调用方回退系统字体
        ——gos_DBCS m_msg 全消息运行时渲染直源，不做逐字符混排）。"""
        pygame.init()
        pygame.display.set_mode((800, 600))  # convert_alpha 依赖显示面（C1/C4 同口径）
        try:
            path = tmp_path / "t.d3f"
            _write_d3f(path)
            font = parse_d3f(path)
            assert font is not None
            assert render_text(font, "机甲") is None
            assert render_text(font, "A甲B") is None  # 整条消息回退（混排不走 d3f）
            assert render_text(font, "LOADING... 50%") is not None  # 纯单字节 → d3f 字形
        finally:
            pygame.quit()


class TestRealAssets:
    """真资产定向（skipif 门控——CI 无资产跳过）：28 个真实 d3f 全解析。"""

    _GRAPHICS = Path(os.path.expanduser("~/.pymc2/mc2-assets/Assets/Graphics"))

    def test_all_real_d3f_parse(self) -> None:
        """全部真实 d3f（新+旧格式）解析成功且字形坐标落在纹理内。"""
        if not self._GRAPHICS.is_dir():
            pytest.skip("无真实 MC2 资产环境")
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            parsed = 0
            for path in sorted(self._GRAPHICS.glob("*.d3f")):
                font = parse_d3f(path)
                assert font is not None, f"{path.name} 解析失败"
                parsed += 1
                for glyph in font.glyphs.values():
                    tex_w, tex_h = font.textures[glyph.tex].get_size()
                    assert glyph.x < tex_w and glyph.y < tex_h, f"{path.name} 字形越界"
            assert parsed >= 28  # 资产库实证总量
        finally:
            pygame.quit()

    def test_official_font_glyph_incoherence(self) -> None:
        """AgencyFB20 真件：'A' 字形掩码密度合理（ink 0.2-0.6——错切口径会
        打散字形密度）。"""
        if not self._GRAPHICS.is_dir():
            pytest.skip("无真实 MC2 资产环境")
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            font = parse_d3f(self._GRAPHICS / "AgencyFB20.d3f")
            assert font is not None and font.height == 28
            texture = font.textures[0]
            assert texture.get_size() == (256, 256)
            glyph = font.glyphs[65]  # 'A'
            ink = sum(
                1
                for dy in range(font.height)
                for dx in range(glyph.w)
                if texture.get_at((glyph.x + dx, glyph.y + dy))[3] > 32
            )
            ratio = ink / (glyph.w * font.height)
            assert 0.2 <= ratio <= 0.6, f"'A' ink 密度 {ratio:.2f} 越界"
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


class TestOfficialFontAdapter:
    """W8 全 UI 换装适配器：ASCII 走官方字形 / CJK 整条回退系统字体
    （gos_DBCS 运行时语义）+ bold 状态保持。"""

    def test_ascii_uses_official_glyphs(self, tmp_path: object) -> None:
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            pack = _pack_with_font(tmp_path)
            official = pack.official_font(17)
            assert isinstance(official, D3FFont)
            adapter = OfficialFontAdapter(official, 17)
            surface = adapter.render("ABC", True, (255, 210, 90))
            expected = sum(official.glyphs[c].a + official.glyphs[c].w + official.glyphs[c].c for c in map(ord, "ABC"))
            assert surface.get_width() == expected  # 官方字形组装宽度（非系统字体）
        finally:
            pygame.quit()

    def test_cjk_falls_back_to_system_font(self, tmp_path: object) -> None:
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            pack = _pack_with_font(tmp_path)
            official = pack.official_font(17)
            assert isinstance(official, D3FFont)
            adapter = OfficialFontAdapter(official, 17)
            official_surface = adapter.render("ABC", True, (255, 255, 255))
            cjk_surface = adapter.render("机甲", True, (255, 255, 255))
            assert render_text(official, "机甲") is None  # 官方字形不可用
            assert cjk_surface.get_height() > 0
            assert (
                cjk_surface.get_width() != official_surface.get_width()
                or cjk_surface.get_size() != official_surface.get_size()
            )
            # 回退面由系统字体渲染（基类 render 路径——高度=基类字号域）
            assert isinstance(cjk_surface, pygame.Surface)
        finally:
            pygame.quit()

    def test_bold_state_restored_after_swap(self, tmp_path: object) -> None:
        pygame.init()
        pygame.display.set_mode((800, 600))
        try:
            pack = _pack_with_font(tmp_path)
            official = pack.official_font(17)
            assert isinstance(official, D3FFont)
            adapter = OfficialFontAdapter(official, 17)
            adapter.set_bold(True)
            bold_surface = adapter.render("LOADING", True, (255, 255, 255))
            normal = OfficialFontAdapter(official, 17).render("LOADING", True, (255, 255, 255))
            # bold 走基类 fallback（官方 d3f 无 bold 语义）——官方路径同宽（set_bold 不影响 d3f 渲染）
            assert bold_surface.get_width() == normal.get_width()
            assert adapter.get_bold() is True  # 基类状态保持
        finally:
            pygame.quit()
