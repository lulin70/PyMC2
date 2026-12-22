"""官方 .d3f 字体文件解析（Font3D.hpp D3DFontData1 pack(1) 直源）+ 官方字形渲染。

许可红线（微软 2006 Shared Source 许可，同 mc2_assets）：官方字体资产仅限
用户本机加载，零打包零分发。

D3DFontData1 布局（Font3D.hpp:35-50 pack(1) 实证）：
- dwSig "D3F4"（0x34463344，FontEdit 4.0+）+ szFaceName[64] + iSize（GDI LF
  负高语义，实证 -23）+ bItalic(1) + iWeight（实证 700 bold）+ iTextureCount
  （实证 1）+ dwFontHeight（实证 28）= 85 字节头；
- 字形表 bTexture/bX/bY/bW 各 256 字节 + cA/cC 各 256 字节（signed 前后距）；
- 尾部内嵌纹理 = D3DFontTexture(dwSize + BGRA 像素)，128×128×4=65536 字节
  （AgencyFB20.d3f 实证）——自包含（不依赖 font.tga）。dwSize 实测 256
  （非 65536，语义未定）——纹理定位改从文件尾反推（不依赖 dwSize）。

DBCS：官方 gos_DBCS 为运行时系统字体渲染（Font3D_DBCS_Storage.hpp m_msg
缓冲动态 quad）——PyMC2 CJK 文案沿用系统 TTF 口径一致（.d3f 覆盖 ASCII
33-255，FontInfo CharCount 有效域 33-256 直源）。"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import pygame

D3F_SIG = 0x34463344  # "D3F4"（FontEdit 4.0+）
_HEADER_SIZE = 85  # sig(4) + faceName(64) + iSize(4) + bItalic(1) + iWeight(4) + iTextureCount(4) + dwFontHeight(4)
_GLYPH_TABLE_SIZE = 256 * 4  # bTexture/bX/bY/bW
_ADJUST_TABLE_SIZE = 256 * 2  # cA/cC（signed char）
TEX_SIZE_PX = 128  # 图集边长（AgencyFB20 实证 128×128×4=65536）
CHAR_RANGE = (33, 256)  # FontInfo CharCount 有效域（Font3D.hpp:71 直源）


@dataclass(frozen=True)
class D3FGlyph:
    """单字形网格定位 + 前后距（D3DFontData1 bX/bY/bW/cA/cC 直源）。"""

    x: int
    y: int
    w: int
    a: int
    c: int


@dataclass(frozen=True)
class D3FFont:
    """官方 .d3f 字体解析结果：字形表 + 内嵌图集（渲染单点消费）。"""

    face: str
    height: int
    texture: pygame.Surface
    glyphs: dict[int, D3FGlyph]


def parse_d3f(path: Path) -> D3FFont | None:
    """.d3f → D3FFont（签名/尺寸/表越界容错 → None 回退系统字体）。

    纹理定位：单纹理（实证口径）从文件尾反推——pixels = len(data) - 边长²×4
    （AgencyFB20/agencyfb17 总长 67161 = 1621 头表 + 4(dwSize) + 65536 实证；
    dwSize 实测 256 ≠ 65536，语义未定不作定位依据）。多纹理计数逐块扫描
    dwSize（未实证——挂起留痕）。"""
    try:
        data = path.read_bytes()
        if len(data) < _HEADER_SIZE:
            return None
        (sig,) = struct.unpack_from("<I", data, 0)
        if sig != D3F_SIG:
            return None
        face = data[4:68].split(b"\0")[0].decode("ascii", errors="replace")
        (_i_size,) = struct.unpack_from("<i", data, 68)
        _b_italic = data[72]
        (_i_weight,) = struct.unpack_from("<i", data, 73)
        (i_texture_count,) = struct.unpack_from("<i", data, 77)
        (dw_font_height,) = struct.unpack_from("<I", data, 81)
        base = _HEADER_SIZE
        tex_ids = data[base : base + 256]
        xs = data[base + 256 : base + 512]
        ys = data[base + 512 : base + 768]
        ws = data[base + 768 : base + 1024]
        c_a = struct.unpack_from("<256b", data, base + 1024)
        c_c = struct.unpack_from("<256b", data, base + 1280)
        tail_start = base + _GLYPH_TABLE_SIZE + _ADJUST_TABLE_SIZE
        pixels_off = _find_texture_offset(data, tail_start, i_texture_count)
        if pixels_off is None:
            return None
        surface = pygame.image.frombuffer(
            data[pixels_off : pixels_off + TEX_SIZE_PX * TEX_SIZE_PX * 4], (TEX_SIZE_PX, TEX_SIZE_PX), "BGRA"
        ).convert_alpha()
        glyphs: dict[int, D3FGlyph] = {}
        for code in range(CHAR_RANGE[0], CHAR_RANGE[1]):
            width = ws[code]
            if width <= 0:
                continue  # 空槽字形（CodePage 未覆盖）不入表
            glyphs[code] = D3FGlyph(x=xs[code], y=ys[code], w=width, a=c_a[code], c=c_c[code])
        if not glyphs:
            return None
        _ = tex_ids  # 单纹理口径（iTextureCount 实证 1）；多纹理挂起留痕
        return D3FFont(face=face, height=dw_font_height, texture=surface, glyphs=glyphs)
    except (OSError, struct.error, pygame.error):
        return None


def _find_texture_offset(data: bytes, tail_start: int, texture_count: int) -> int | None:
    """字形表尾 → 内嵌纹理像素偏移。

    单纹理（实证）：文件尾反推 pixels_off = len(data) - 边长²×4，要求像素区
    起点前至少留有 dwSize 四字节槽位；多纹理计数（未实证）从字形表尾顺序
    扫描 dwSize == 边长²×4，命中首块即返回其像素偏移。"""
    expected = TEX_SIZE_PX * TEX_SIZE_PX * 4
    if texture_count <= 1:
        pixels_off = len(data) - expected
        if pixels_off < tail_start + 4:
            return None
        return pixels_off
    offset = tail_start
    for _ in range(texture_count):
        if offset + 4 > len(data):
            return None
        (dw_size,) = struct.unpack_from("<I", data, offset)
        if dw_size != expected:
            return None  # 非 128 口径纹理（本波不支持）——挂起留痕
        if offset + 4 + dw_size > len(data):
            return None
        return offset + 4  # 多纹理取首块（官方多纹理文件未实证——挂起留痕）
    return None


def render_text(font: D3FFont, text: str) -> pygame.Surface | None:
    """ASCII 文本 → 官方字形组装面（原色 blit；非 ASCII 字符跳过——CJK 由
    调用方系统字体渲染，gos_DBCS 运行时系统字体语义一致）。空串/无有效字形
    → None（调用方回退）。"""
    parts: list[tuple[pygame.Surface, int, int]] = []
    cursor_x = 0
    for ch in text:
        glyph = font.glyphs.get(ord(ch)) if ord(ch) < CHAR_RANGE[1] else None
        if glyph is None:
            continue
        area = pygame.Rect(glyph.x, glyph.y, glyph.w, font.height)
        clipped = area.clip(pygame.Rect(0, 0, TEX_SIZE_PX, TEX_SIZE_PX))
        if clipped.width <= 0:
            continue
        parts.append((font.texture.subsurface(clipped), cursor_x + glyph.a, 0))
        cursor_x += glyph.a + clipped.width + glyph.c
    if not parts:
        return None
    surface = pygame.Surface((max(1, cursor_x), font.height), pygame.SRCALPHA)
    for piece, x, y in parts:
        surface.blit(piece, (x, y))
    return surface
