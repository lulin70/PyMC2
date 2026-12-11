"""T5-1 .txm 纹理链单测（docs/TRUE3D_DESIGN_20261209.md §8/T5）。

纯逻辑钉（CI 可跑）：LZW 位流手构造（CLEAR + 字面量 + EOF）。
真资产钉（本地取证）：真实 .txm 解压 16384 B + lst 解析 + textureData 位分解。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pymc2.infrastructure.txm import (
    HASH_CLEAR,
    HASH_EOF,
    TXM_PIXEL_BYTES,
    TxmParseError,
    base_index,
    decode_tile,
    load_texture_list,
    lz_decomp,
    overlay_index,
    parse_txm,
)

_ASSET_TEX = Path.home() / ".pymc2/mc2-assets/Data/Textures"
_require_asset = pytest.mark.skipif(
    not (_ASSET_TEX / "mc2_04.lst").exists(), reason="无真实 MC2 资产环境（CI 跳过；本地取证）"
)


def pack_codes(codes: list[int]) -> bytes:
    """LSB-first 位打包（lzdecomp.cpp GetCode 逆操作）——宽度跟随解码器状态机
    （9 位起、freeIndex 达 maxIndex 且宽 <12 时宽 +1；CLEAR 重置 + 下一 code 跳过）。"""
    acc = 0
    nbits = 0
    out = bytearray()
    width = 9
    free = 258
    max_index = 512
    skip_free = False  # CLEAR 后的字面量不加表项（解码器 CLEAR 分支口径）
    for code in codes:
        acc |= code << nbits
        nbits += width
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8
        if code == HASH_CLEAR:
            width = 9
            free = 258
            max_index = 512
            skip_free = True
            continue
        if skip_free:
            skip_free = False
            continue
        free += 1
        if free >= max_index and width < 12:
            width += 1
            max_index *= 2
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


class TestLzwSynthetic:
    """纯逻辑钉：手构造位流（无资产依赖）。"""

    def test_clear_then_literals(self) -> None:
        """CLEAR → 字面量直出（ClearHash 内联提码口径）。"""
        stream = pack_codes([HASH_CLEAR, 65, 66, 67, HASH_EOF])
        assert lz_decomp(stream) == b"ABC"

    def test_width_growth_output(self) -> None:
        """宽度增长后 code 提取不错位（长字面量流穿过 9→10→11 位切换）。"""
        codes = [HASH_CLEAR] + [c % 256 for c in range(1, 522)] + [HASH_EOF]
        out = lz_decomp(pack_codes(codes))
        assert len(out) >= 500  # 尾部边界（end−3）语义允许丢最后几个 code

    def test_truncated_stream_returns_partial(self) -> None:
        """流截断（无 EOF）→ 返回已解出部分（get_code None 口径，不抛）。

        end−3 保护下第三字面量（bitpos=18 → i=2 > len−3=1）不可读——源码边界语义。"""
        stream = pack_codes([HASH_CLEAR, 72, 73])
        assert lz_decomp(stream) == b"H"


@_require_asset
class TestTxmRealAssets:
    """真资产钉：真实 .txm / .lst / pak textureData（本地全量取证）。"""

    def test_parse_txm_64x64_rgba(self) -> None:
        pixels = parse_txm(_ASSET_TEX / "218959117.00000329.txm")
        assert len(pixels) == TXM_PIXEL_BYTES  # 64×64×4 = 16384 B（无头像素图）

    def test_parse_txm_bad_size_raises(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.txm"
        bad.write_bytes(b"\x00" * 16)  # 16 B ≠ 16384 B → 尺寸不符
        with pytest.raises(TxmParseError):
            parse_txm(bad)

    def test_load_texture_list_m04(self) -> None:
        names = load_texture_list(_ASSET_TEX / "mc2_04.lst")
        assert len(names) == 283
        assert names[0].endswith(".txm")

    def test_decode_tile_by_index(self) -> None:
        pixels = decode_tile(_ASSET_TEX / "mc2_04.lst", _ASSET_TEX, 85)
        assert len(pixels) == TXM_PIXEL_BYTES

    def test_texture_data_bit_split(self) -> None:
        """textureData u32 位分解（Vertex.h:43-46：低 16 Base、高 16 Overlay）。"""
        assert base_index(0x0000_0002) == 2
        assert overlay_index(0x014E_0002) == 0x014E  # 高 16 = 334
        assert overlay_index(0xFFFF_0002) == 0xFFFF  # 无 overlay 占位
        assert base_index(0xFFFF_02E9) == 0x02E9  # 745（m04 高频索引）
