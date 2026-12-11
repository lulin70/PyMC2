"""MC2 .txm 地形纹理链解析（T5-1，docs/TRUE3D_DESIGN_20261209.md §8/T5）。

源码考证（MCLib/TerrTxm.cpp + Vertex.h + quad.cpp + lzdecomp.cpp 直源）：

- ``textureData`` u32（pak PostcompVertex offset 16）**不是** RGBA 颜色（W1 判定
  勘误）：低 16 位 = Base TXM 索引（quad.cpp:110-114 ``textureData & 0x0000ffff``
  → getTextureHandle），高 16 位 = Overlay TXM 索引（Vertex.h:43-46；0xFFFF =
  无 overlay）；
- Base TXM 索引 → 任务纹理清单（``Data/Textures/<mission>.lst``，null 分隔文件名
  序列，TerrTxm.cpp:77 listPath）第 N 项；
- ``.txm`` 文件 = ``%08d.%08d.txm``（<baseHandle>.<overlayIndex>.txm，TerrTxm.cpp
  :1116），内容为 LZ 压缩的 **64×64 RGBA8888 无头像素图**（16384 B；txmmgr
  textureFromMemoryAlpha 口径）；
- LZ = LZW 变体（lzdecomp.cpp x86 asm）：9 位码起步、freeIndex 达 maxIndex 且
  宽 <12 时宽 +1（mask×2+1、max×2）、CLEAR=256 重置（下一 code 为字面量）、
  EOF=257、表项 = (前缀 chain, 链末字符)。

资产现状裁决（T5-S1 全网考证）：Shared Source release 的 ``Data/Textures`` 仅含
100/283+ 个 txm（m04 引用 283 个、公开渠道仅 3 个且零使用）——base tile 纹理
全网缺失；本模块先落地解码链（ISO/完整资产到位后
:meth:`MC2AssetPack.load_terrain_txm` 自动启用真链），当前 3D 地形纹理走
Random_Maps biome 整图连续 UV（T5-1b，观感对齐原版大区块连续纹理）。
"""

from __future__ import annotations

import struct
from pathlib import Path

BASE_BITS = 9
MAX_BIT_INDEX = 1 << BASE_BITS
HASH_CLEAR = 256  # lzdecomp.cpp：重置表命令码
HASH_EOF = 257  # lzdecomp.cpp：结束码
TXM_TILE_PX = 64  # TERRAIN_TXM_SIZE（TerrTxm.cpp initTexture TGA header 口径）
TXM_PIXEL_BYTES = TXM_TILE_PX * TXM_TILE_PX * 4  # RGBA8888 无头


class TxmParseError(ValueError):
    """.txm 解压/尺寸校验失败（流截断、尺寸不符）。"""


def lz_decomp(src: bytes) -> bytes:
    """MC2 LZW 变体解压（lzdecomp.cpp 直源移植；返回解压字节流）。

    语义钉：CLEAR 后下一 code 为字面量（ClearHash 内联提码直出低字节）；
    表项 chain = 上一 code（源码加表项先于 LZOldChain 更新）；KwKwK（code ==
    freeIndex）串 = oldChain 串 + oldSuffix。
    """
    dest = bytearray()
    table: dict[int, tuple[int, int]] = {}
    width = BASE_BITS
    code_mask = MAX_BIT_INDEX - 1
    max_index = MAX_BIT_INDEX
    free_index = 258
    old_chain = 0
    old_suffix = 0
    bitpos = 0
    src_len = len(src)

    def get_code() -> int | None:
        nonlocal bitpos
        i = bitpos >> 3
        if i > src_len - 3:  # cmp esi, srcBufEnd(=end-3); ja error——末 3 字节内允许读
            return None
        dword = int.from_bytes(src[i : i + 4].ljust(4, b"\x00"), "little")  # 越界 1 字节补 0（x86 垫）
        code = (dword >> (bitpos & 7)) & code_mask
        bitpos += width
        return code

    while True:
        code = get_code()
        if code is None or code == HASH_EOF:
            break
        if code == HASH_CLEAR:
            table = {}
            width = BASE_BITS
            code_mask = MAX_BIT_INDEX - 1
            max_index = MAX_BIT_INDEX
            free_index = 258
            literal = get_code()  # CLEAR 后下一 code = 字面量
            if literal is None or literal >= HASH_CLEAR:
                break
            old_chain = literal
            old_suffix = literal & 0xFF
            dest.append(literal & 0xFF)
            continue
        prev_code = old_chain
        if code < 256:  # 字面量：直出（隐式单字符表项）
            dest.append(code)
            table[free_index] = (prev_code, code)
            old_chain = code
            old_suffix = code
        else:
            if code >= free_index:  # KwKwK：串 = oldChain 串 + oldSuffix
                chain, suffix = old_chain, old_suffix
            else:
                chain, suffix = table[code]
            stack = [suffix]
            while chain > 255:  # 逆推链到首字符（≤255）
                chain, suffix = table[chain]
                stack.append(suffix)
            stack.append(chain)
            dest.extend(reversed(stack))  # 链正向输出
            if code >= free_index:
                table[free_index] = (prev_code, old_suffix)  # KwKwK：串尾接 first(prev)
            else:
                table[free_index] = (prev_code, chain)  # 正常：prevString + first(cur)
            old_chain = code
            old_suffix = chain  # 当前串首字符（ChainEnd al 口径）
        free_index += 1
        if free_index >= max_index and width < 12:
            width += 1
            code_mask = code_mask * 2 + 1
            max_index *= 2
    return bytes(dest)


def parse_txm(path: Path) -> bytes:
    """.txm 文件 → 64×64 RGBA 像素（16384 B；尺寸不符抛 TxmParseError）。"""
    pixels = lz_decomp(path.read_bytes())
    if len(pixels) != TXM_PIXEL_BYTES:
        raise TxmParseError(f"{path.name}: decompressed {len(pixels)} B, expected {TXM_PIXEL_BYTES}")
    return pixels


def txm_filename(type_info: int, overlay: int) -> str:
    """官方 txm 文件名（TerrTxm.cpp:1116/1318 直源）：``%08d.%08d.txm``。

    typeInfo = quad 四角 terrainType 打包 u32（mapdata.cpp:228-231 calcTransitions：
    v1 + v2<<8 + v3<<16 + v4<<24）；overlay = textureData 高 16 位（65535 = 无）。"""
    return f"{type_info:08d}.{overlay:08d}.txm"


def decode_txm_file(path: Path) -> bytes:
    """按 (typeInfo, overlay) 命中的 .txm 文件 → 64×64 RGBA 像素。"""
    return parse_txm(path)


def load_texture_list(lst_path: Path) -> tuple[str, ...]:
    """任务 .lst（null 分隔文件名序列，TerrTxm.cpp:77 readString 口径）→ 文件名元组。"""
    return tuple(
        entry.decode("ascii", "replace").strip().split("\\")[-1].split("/")[-1]
        for entry in lst_path.read_bytes().split(b"\x00")
        if entry.strip()
    )


def decode_tile(lst_path: Path, textures_dir: Path, index: int) -> bytes:
    """Base TXM 索引 → 64×64 RGBA 像素（quad.cpp:110-114 低 16 位直源）。"""
    names = load_texture_list(lst_path)
    if not 0 <= index < len(names):
        raise TxmParseError(f"texture index {index} out of range ({len(names)} entries)")
    return parse_txm(textures_dir / names[index])


def pixels_to_surface(pixels: bytes):
    """RGBA 像素 → pygame Surface（GL 纹理上传消费；延迟导入防测试环境依赖）。

    字节序钉：txm 像素 dword = GOS 原生 BGRA（textureFromMemoryAlpha 口径，
    x86 LE 内存序 B,G,R,A）→ frombytes 按 BGRA 解释再转 straight RGBA。"""
    import pygame

    surface = pygame.image.frombytes(pixels, (TXM_TILE_PX, TXM_TILE_PX), "BGRA")
    return surface.convert_alpha()


def pixels_to_surface_from_bytes(data: bytes):
    """.txm 原始字节流 → 解压 → Surface（尺寸不符抛 TxmParseError）。"""
    pixels = lz_decomp(data)
    if len(pixels) != TXM_PIXEL_BYTES:
        raise TxmParseError(f"decompressed {len(pixels)} B, expected {TXM_PIXEL_BYTES}")
    return pixels_to_surface(pixels)


def overlay_index(texture_data: int) -> int:
    """textureData 高 16 位 → Overlay TXM 索引（0xFFFF = 无 overlay）。"""
    return (texture_data >> 16) & 0xFFFF


def base_index(texture_data: int) -> int:
    """textureData 低 16 位 → Base TXM 索引（quad.cpp:110-114 直源）。"""
    return texture_data & 0xFFFF


_TXM_HEADER_STRUCT = struct.Struct("<I")  # 占位：.txm 无文件头（解压流即像素）——留痕
