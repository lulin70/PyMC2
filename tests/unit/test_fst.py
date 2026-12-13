"""MC2 FastFile 归档单测（T5-5，docs/TRUE3D_DESIGN_20261209.md §8/T5-5）。

纯逻辑钉（CI 可跑）：合成 fst 往返（索引/提取/usize 校验）、双 magic 变体、
坏 magic 拒绝、损坏项跳过计数。真资产钉（本地取证）：零售版 textures.fst
5351 项 + tgl.fst 4666 项（0xFADDECAF 变体）。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from pymc2.infrastructure.fst import FastFileError, extract_all, extract_entry, read_index

_RETAIL_FST = Path("/tmp/mc2_iso/MechCommander 2/Game Files/textures.fst")
_require_asset = pytest.mark.skipif(
    not _RETAIL_FST.exists(),
    reason="无零售版 fst 环境（CI 跳过；本地取证）",
)


def _build_fst(path: Path, files: dict[str, bytes], magic: int = 0xCADDECAF) -> None:
    """合成 FastFile（条目 = zlib 压缩；格式 = fst.py 直源口径）。"""
    payloads = [(name, zlib.compress(data)) for name, data in files.items()]
    offset = 8 + len(payloads) * 266
    out = bytearray(struct.pack("<II", magic, len(payloads)))
    for name, compressed in payloads:
        raw = name.encode("ascii")[:249]
        out += struct.pack("<IIII", offset, len(compressed), len(files[name]), 0)
        out += raw + b"\x00" * (250 - len(raw))
        offset += len(compressed)
    for _name, compressed in payloads:
        out += compressed
    path.write_bytes(bytes(out))


class TestSyntheticFst:
    """合成 fst 往返钉（CI 可跑）。"""

    def test_round_trip(self, tmp_path: Path) -> None:
        fst = tmp_path / "test.fst"
        _build_fst(fst, {"data\\a.txm": b"hello-world", "data\\64\\b.tga": bytes(range(256))})
        entries = read_index(fst)
        assert [e.name for e in entries] == ["data/a.txm", "data/64/b.tga"]  # 反斜杠归一
        assert entries[1].usize == 256
        data = extract_entry(fst, entries[0])
        assert data == b"hello-world"

    def test_extract_all(self, tmp_path: Path) -> None:
        fst = tmp_path / "test.fst"
        _build_fst(fst, {"a.bin": b"AAA", "sub/b.bin": b"BBBB"})
        ok, skipped = extract_all(fst, tmp_path / "out")
        assert (ok, skipped) == (2, 0)
        assert (tmp_path / "out" / "sub" / "b.bin").read_bytes() == b"BBBB"

    def test_variant_magic_accepted(self, tmp_path: Path) -> None:
        fst = tmp_path / "test.fst"
        _build_fst(fst, {"x.tgl": b"ok"}, magic=0xFADDECAF)  # tgl.fst 变体（实测）
        assert [e.name for e in read_index(fst)] == ["x.tgl"]

    def test_bad_magic_rejected(self, tmp_path: Path) -> None:
        fst = tmp_path / "test.fst"
        _build_fst(fst, {"x": b"ok"}, magic=0xDEADBEEF)
        with pytest.raises(FastFileError):
            read_index(fst)

    def test_corrupt_entry_counted_and_skipped(self, tmp_path: Path) -> None:
        fst = tmp_path / "test.fst"
        _build_fst(fst, {"good.bin": b"GG", "bad.bin": b"BB"})
        blob = bytearray(fst.read_bytes())
        blob[-1] ^= 0xFF  # 破坏末项 zlib 尾部
        fst.write_bytes(bytes(blob))
        ok, skipped = extract_all(fst, tmp_path / "out")
        assert (ok, skipped) == (1, 1)  # good 项成功 + 末项损坏计 skip（继续不中断）


@_require_asset
class TestRetailFst:
    """真资产钉：零售版 fst（本地取证）。"""

    def test_textures_fst_index(self) -> None:
        entries = read_index(_RETAIL_FST)
        assert len(entries) == 5351  # 与 RIP 残片提取数精确一致
        assert all(e.name.startswith("data/textures/") for e in entries)

    def test_tgl_fst_variant(self) -> None:
        entries = read_index(Path("/tmp/mc2_iso/MechCommander 2/Game Files/tgl.fst"))
        assert len(entries) == 4666  # 0xFADDECAF 变体 magic 命中
        assert any(e.name.endswith(".tgl") for e in entries)
