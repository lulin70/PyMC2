"""MC2 FastFile 归档解析（T5-5，0xCADDECAF 格式——T5-1c 考证直源移植）。

开发者侧提取工具（scripts/——非游戏运行时模块，由 tests/unit/test_fst.py
与资产取证工作流真实调用）。

格式（textures.fst 90,228,307 B 实测收口）：
- 头 8 B：magic u32 = 0xCADDECAF + numFiles u32；
- 索引：numFiles × 266 B entry{offset u32, csize u32, usize u32, crc u32, name[250]}
  （name = Windows 反斜杠路径，\0 截断；索引后紧跟第一项数据）；
- 每项数据 = zlib 流（decompressed == usize 校验）。

用途：零售版 textures.fst/tgl.fst 等资产包 → 逐项提取（官方资产零入库——
只落 ~/.pymc2/mc2-assets/）。"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

FASTFILE_MAGICS = (0xCADDECAF, 0xFADDECAF)  # textures/art/mission/misc = CA；tgl.fst = FA 变体（实测）
_ENTRY_SIZE = 266  # offset/csize/usize/crc 各 4 B + name[250]
_HEADER_SIZE = 8


class FastFileError(Exception):
    """FastFile 结构性失败（magic 不符/索引越界/单项损坏）。"""


@dataclass(frozen=True)
class FastFileEntry:
    """单文件索引项（路径 = 归一化 POSIX 相对路径）。"""

    name: str
    offset: int
    csize: int
    usize: int
    crc: int


def read_index(path: Path) -> list[FastFileEntry]:
    """FastFile → 索引清单（magic/尺寸校验；路径反斜杠 → POSIX 归一）。"""
    blob = path.read_bytes()
    if len(blob) < _HEADER_SIZE:
        raise FastFileError(f"{path.name}: too small ({len(blob)} B)")
    magic, num_files = struct.unpack_from("<II", blob, 0)
    if magic not in FASTFILE_MAGICS:
        raise FastFileError(f"{path.name}: bad magic 0x{magic:08X}")
    entries: list[FastFileEntry] = []
    for index in range(num_files):
        base = _HEADER_SIZE + index * _ENTRY_SIZE
        if base + _ENTRY_SIZE > len(blob):
            raise FastFileError(f"{path.name}: entry {index} beyond EOF")
        offset, csize, usize, crc = struct.unpack_from("<IIII", blob, base)
        raw_name = blob[base + 16 : base + _ENTRY_SIZE].split(b"\x00")[0].decode("ascii", "replace")
        name = raw_name.replace("\\", "/").lstrip("/")
        entries.append(FastFileEntry(name=name, offset=offset, csize=csize, usize=usize, crc=crc))
    return entries


def extract_entry(path: Path, entry: FastFileEntry) -> bytes:
    """单项 zlib 解压 + usize 校验（损坏 → FastFileError）。

    留痕：entry.crc 为官方自定义校验（非 zlib.crc32/adler32——实测 0x07E0F71D
    皆不匹配），不参与校验；usize + zlib 流完整性为正确性口径。"""
    with path.open("rb") as handle:
        handle.seek(entry.offset)
        payload = handle.read(entry.csize)
    data = zlib.decompress(payload)
    if len(data) != entry.usize:
        raise FastFileError(f"{path.name}:{entry.name}: usize {len(data)} != {entry.usize}")
    return data


def extract_all(path: Path, dest_dir: Path, *, predicate=None) -> tuple[int, int]:
    """全量提取 → dest_dir（predicate 过滤；返回 (成功, 跳过)）。

    目录结构按归档内相对路径重建；失败单项计数并继续（残片容忍口径）。"""
    entries = read_index(path)
    ok = skipped = 0
    for entry in entries:
        if predicate is not None and not predicate(entry):
            skipped += 1
            continue
        target = dest_dir / entry.name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.write_bytes(extract_entry(path, entry))
        except (FastFileError, zlib.error, OSError):
            skipped += 1
            continue
        ok += 1
    return ok, skipped
