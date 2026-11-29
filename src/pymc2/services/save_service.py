"""W4 存/读档服务：原子写盘 + 白名单文件名 + 大小限制（docs/W4_DESIGN_20261129.md §5）。

与 loadout_service.py 同款模式：固定根目录（~/.pymc2/saves）、错误枚举不 raise
（GUI/主循环消费错误码）、原子写（tmp + os.replace）防损坏。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from pymc2.domain.save_game import SCHEMA_VERSION, SaveGame

SAVES_DIR = Path.home() / ".pymc2" / "saves"
_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_MAX_JSON_BYTES = 5 * 1024 * 1024  # FR-6.4：存档 ≤5MB（防 DoS）


class SaveError(Exception):
    """存/读档失败（错误码枚举，调用方按码提示，零异常泄漏）。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class SaveService:
    """单槽存档服务（MVP 固定 quicksave；文件名参数留多槽扩展）。"""

    def __init__(self, root: Path = SAVES_DIR) -> None:
        self.root = root

    def _path(self, name: str) -> Path:
        """文件名白名单校验（防路径穿越，loadout 同款）。"""
        if not _NAME_RE.fullmatch(name):
            raise SaveError("BAD_NAME", name)
        return self.root / f"{name}.json"

    def save(self, game_save: SaveGame, name: str = "quicksave") -> Path:
        """原子写盘：tmp 落盘 → os.replace 覆盖（损坏中断不破坏旧档）。"""
        path = self._path(name)
        payload = json.dumps(game_save.to_dict(), ensure_ascii=False)
        encoded = payload.encode("utf-8")
        if len(encoded) > _MAX_JSON_BYTES:
            raise SaveError("TOO_LARGE", f"{len(encoded)} bytes > {_MAX_JSON_BYTES}")
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)
        return path

    def load(self, name: str = "quicksave") -> SaveGame:
        """读档：损坏/超限/版本不符 → SaveError 枚举码（不 raise 泄漏）。"""
        path = self._path(name)
        if not path.exists():
            raise SaveError("NOT_FOUND", str(path))
        raw = path.read_bytes()
        if len(raw) > _MAX_JSON_BYTES:
            raise SaveError("TOO_LARGE", f"{len(raw)} bytes")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise SaveError("BAD_JSON", str(exc)) from exc
        if not isinstance(data, dict):
            raise SaveError("BAD_JSON", "root is not an object")
        try:
            return SaveGame.from_dict(data)
        except (KeyError, TypeError, ValueError) as exc:
            raise SaveError("BAD_SCHEMA", str(exc)) from exc


__all__ = ["SAVES_DIR", "SCHEMA_VERSION", "SaveError", "SaveService"]
