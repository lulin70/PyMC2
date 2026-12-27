"""官方 .d3f 字体文件解析（Font3D.hpp 双格式直源）+ 官方字形渲染。

许可红线（微软 2006 Shared Source 许可，同 mc2_assets）：官方字体资产仅限
用户本机加载，零打包零分发。

新格式 FontEdit 4.0+（sig "D3F4" = 0x34463344，Font3D.hpp:35-50 pack(1)）：
- 85 字节头：dwSig + szFaceName[64] + iSize（GDI 负高语义）+ bItalic(1)
  + iWeight + iTextureCount + dwFontHeight；
- 六字形表（bTexture/bX/bY/bW 各 256 字节 + cA/cC 各 256 signed）= 1621
  字节头表；
- 尾部 N 个 D3DFontTexture 块（:52-56）：DWORD dwSize + dwSize²×1 字节
  alpha 掩码——dwSize = 纹理边长实证（AgencyFB20：总长 67161 = 1621 + 4
  + 256²，bX max 254 / bY max 196 > 127 → 纹理必为 256×256；Arial Narrow
  18009 = 1621 + 4 + 128² 同构）；bTexture[code] 选块（:44 直源——多纹理
  每字符纹理索引）。

旧格式 FontEdit 3.x（sig "D3DF" = 0x46443344，Font3D.hpp:17-28）：
- 5136 字节头：dwSig + dwWidth + dwFontHeight + dwHeight + dwX/dwY/
  dwWidths（DWORD×256）+ nA/nC（int×256）；
- 尾部 dwWidth×dwHeight×1 字节掩码（Impact11 实证 256×256、LucidaConsol7
  128×128、abbey14 512×512）。

渲染语义：1 字节/像素 = 单色 alpha 掩码（色彩不在纹理内，官方 drawText
调用时着色）——render_text(color) 白掩码 × 着色合成（load_screen 官方
白字语义，缺省白）。

DBCS：gos_DBCS（Font3D_DBCS_Storage.hpp m_msg 8192 缓冲）= 运行时系统
字体渲染整条消息（波2 钉死：render_text 任一 ord>255 → 整串 None 回退）
——PyMC2 CJK 文案沿用系统 TTF 口径一致（d3f CharCount 有效域 33-256 单
字节，Font3D.hpp:71 直源）。"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import pygame

D3F_SIG_NEW = 0x34463344  # "D3F4"（FontEdit 4.0+）
D3F_SIG_OLD = 0x46443344  # "D3DF"（FontEdit 3.x）
_HEADER_SIZE = 85  # sig(4) + faceName(64) + iSize(4) + bItalic(1) + iWeight(4) + iTextureCount(4) + dwFontHeight(4)
_HEADER_SIZE_OLD = 16 + 256 * 4 * 5  # sig(4)+dwWidth+dwFontHeight+dwHeight + dwX/dwY/dwWidths/nA/nC（各 256×4）
CHAR_RANGE = (33, 256)  # FontInfo CharCount 有效域（Font3D.hpp:71 直源）
_DEFAULT_COLOR = (255, 255, 255)  # 官方白字语义（load_screen 实证口径）


@dataclass(frozen=True)
class D3FGlyph:
    """单字形网格定位 + 所属纹理 + 前后距（D3DFontData1 bX/bY/bW/cA/cC 直源）。"""

    x: int
    y: int
    w: int
    a: int
    c: int
    tex: int = 0


@dataclass(frozen=True)
class D3FFont:
    """官方 .d3f 字体解析结果：字形表 + 内嵌掩码图集（渲染单点消费）。"""

    face: str
    height: int
    textures: tuple[pygame.Surface, ...]
    glyphs: dict[int, D3FGlyph]


def parse_d3f(path: Path) -> D3FFont | None:
    """.d3f → D3FFont（签名/尺寸/表越界容错 → None 回退系统字体）。

    双格式分派：sig "D3F4" 新格式（多纹理块遍历）、"D3DF" 旧格式（单纹理）。"""
    try:
        data = path.read_bytes()
        if len(data) < _HEADER_SIZE:
            return None
        (sig,) = struct.unpack_from("<I", data, 0)
        if sig == D3F_SIG_NEW:
            return _parse_new(data)
        if sig == D3F_SIG_OLD:
            return _parse_old(data)
        return None
    except (OSError, struct.error, pygame.error):
        return None


def _parse_new(data: bytes) -> D3FFont | None:
    """新格式（FontEdit 4.0+）：1621 头表 + N×(dwSize + dwSize²) 纹理块。"""
    face = data[4:68].split(b"\0")[0].decode("ascii", errors="replace")
    (i_texture_count,) = struct.unpack_from("<i", data, 77)
    (dw_font_height,) = struct.unpack_from("<I", data, 81)
    base = _HEADER_SIZE
    tex_ids = data[base : base + 256]
    xs = data[base + 256 : base + 512]
    ys = data[base + 512 : base + 768]
    ws = data[base + 768 : base + 1024]
    c_a = struct.unpack_from("<256b", data, base + 1024)
    c_c = struct.unpack_from("<256b", data, base + 1280)
    textures: list[pygame.Surface] = []
    offset = base + 256 * 6
    for _ in range(max(1, i_texture_count)):  # 官方计数容错（实证全 1）
        if offset + 4 > len(data):
            return None
        (edge,) = struct.unpack_from("<I", data, offset)
        offset += 4
        block = edge * edge  # dwSize = 纹理边长（AgencyFB20 256² 实证）
        if edge <= 0 or offset + block > len(data):
            return None
        textures.append(_mask_surface(data[offset : offset + block], edge, edge))
        offset += block
    glyphs: dict[int, D3FGlyph] = {}
    for code in range(CHAR_RANGE[0], CHAR_RANGE[1]):
        width = ws[code]
        if width <= 0:
            continue  # 空槽字形（CodePage 未覆盖）不入表
        tex = tex_ids[code]
        if tex >= len(textures):
            return None  # bTexture 越界（损坏件容错）
        glyphs[code] = D3FGlyph(x=xs[code], y=ys[code], w=width, a=c_a[code], c=c_c[code], tex=tex)
    if not glyphs or not textures:
        return None
    return D3FFont(face=face, height=dw_font_height, textures=tuple(textures), glyphs=glyphs)


def _parse_old(data: bytes) -> D3FFont | None:
    """旧格式（FontEdit 3.x）：5136 头表 + dwWidth×dwHeight 单掩码。"""
    _sig, dw_width, dw_font_height, dw_height = struct.unpack_from("<IIII", data, 0)
    if dw_width <= 0 or dw_height <= 0:
        return None
    dx = struct.unpack_from("<256I", data, 16)
    dy = struct.unpack_from("<256I", data, 1040)
    dwl = struct.unpack_from("<256I", data, 2064)
    na = struct.unpack_from("<256i", data, 3088)
    nc = struct.unpack_from("<256i", data, 4112)
    block = dw_width * dw_height
    if _HEADER_SIZE_OLD + block > len(data):
        return None
    texture = _mask_surface(data[_HEADER_SIZE_OLD : _HEADER_SIZE_OLD + block], dw_width, dw_height)
    glyphs: dict[int, D3FGlyph] = {}
    for code in range(CHAR_RANGE[0], CHAR_RANGE[1]):
        width = dwl[code]
        if width <= 0 or width > dw_width:
            continue
        glyphs[code] = D3FGlyph(x=dx[code], y=dy[code], w=width, a=na[code], c=nc[code])
    if not glyphs:
        return None
    return D3FFont(face="", height=dw_font_height, textures=(texture,), glyphs=glyphs)


def _mask_surface(mask: bytes, width: int, height: int) -> pygame.Surface:
    """1 字节/像素 alpha 掩码 → 白底 SRCALPHA 面（官方单色掩码语义）。"""
    buf = bytearray(b"\xff\xff\xff\x00" * (width * height))
    for i, value in enumerate(mask):
        buf[i * 4 + 3] = value
    return pygame.image.frombuffer(bytes(buf), (width, height), "RGBA").convert_alpha()


def render_text(font: D3FFont, text: str, color: tuple[int, int, int] = _DEFAULT_COLOR) -> pygame.Surface | None:
    """文本 → 官方字形组装面（单色掩码 × 调用时着色——官方 drawText 语义；
    缺省白 = load_screen 官方白字口径）。

    波2 DBCS 整条消息语义（gos_DBCS m_msg 8192 全消息缓冲直源——Font3D_
    DBCS_Storage.hpp）：任一字符超出单字节域（ord > 255）→ 整串返回 None
    （调用方回退系统字体=gos_DBCS 运行时渲染语义），不做逐字符混排（官方
    DBCS 路径全消息接管）。单字节扩展字符（128-255）仍走 d3f 字形（CharCount
    33-256 直源）。空串/无有效字形 → None（调用方回退）。"""
    if any(ord(ch) > 255 for ch in text):
        return None  # DBCS 整条消息回退（gos_DBCS 全消息语义——波2 钉死）
    parts: list[tuple[pygame.Surface, int, int]] = []
    cursor_x = 0
    for ch in text:
        code = ord(ch)
        glyph = font.glyphs.get(code) if code < CHAR_RANGE[1] else None
        if glyph is None:
            continue
        texture = font.textures[glyph.tex]
        tex_w, tex_h = texture.get_size()
        area = pygame.Rect(glyph.x, glyph.y, glyph.w, font.height)
        clipped = area.clip(pygame.Rect(0, 0, tex_w, tex_h))
        if clipped.width <= 0:
            continue
        parts.append((texture.subsurface(clipped), cursor_x + glyph.a, 0))
        cursor_x += glyph.a + clipped.width + glyph.c
    if not parts:
        return None
    surface = pygame.Surface((max(1, cursor_x), font.height), pygame.SRCALPHA)
    for piece, x, y in parts:
        surface.blit(piece, (x, y))
    if tuple(color) != _DEFAULT_COLOR:
        tinted = surface.copy()
        tinted.fill((*color, 255), special_flags=pygame.BLEND_RGBA_MULT)
        return tinted
    return surface


class OfficialFontAdapter(pygame.font.Font):
    """W8 全 UI 换装适配器（C5 load_screen 口径泛化）：pygame Font 接口实现——
    ASCII 串走官方 d3f 字形（agency fb 官方观感），中文串整条回退系统字体
    （gos_DBCS 运行时渲染语义——render_text 波 2 钉死口径）。继承 pygame.font.Font
    （fallback = 系统默认字体自身）：set_bold/size 等接口直接走基类，类型注解
    兼容 renderer._font 存量标注。"""

    def __init__(self, official: D3FFont, size: int) -> None:
        super().__init__(None, size)
        self._official = official

    def render(  # type: ignore[override]  # pygame Font.render 签名兼容（含 bgcolor 缺省）
        self,
        text: str,
        antialias: bool = True,
        color: tuple[int, int, int] | tuple[int, int, int, int] = (255, 255, 255),
        bgcolor: tuple[int, int, int] | tuple[int, int, int, int] | None = None,
    ) -> pygame.Surface:
        rgb = color[:3] if isinstance(color, tuple) else _DEFAULT_COLOR
        surface = render_text(self._official, text, rgb)
        if surface is not None:
            return surface
        return super().render(text, antialias, color, bgcolor)
