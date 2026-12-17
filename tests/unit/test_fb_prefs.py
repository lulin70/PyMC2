"""F-B prefs 持久化单测（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-B）。

官方键名口径（MechCmd2.cpp:1359-1389）：View0Zoom/View0Tilt..View3Zoom/View3Tilt，
Zoom 缺省 300px（1200wu÷4）、Tilt 缺省 35°。损坏/缺档/键缺逐级回缺省不炸
（security 条件；旧档缺键兼容 W8 先例）。"""

from __future__ import annotations

import json
from pathlib import Path

from pymc2.infrastructure.prefs import (
    DEFAULT_VIEW,
    VIEW_SLOTS,
    load_camera_views,
    save_camera_views,
)


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    views = load_camera_views(tmp_path / "absent.json")
    assert views == [DEFAULT_VIEW for _ in range(VIEW_SLOTS)]


def test_corrupt_file_returns_defaults(tmp_path: Path) -> None:
    path = tmp_path / "prefs.json"
    path.write_text("not-json{{", encoding="utf-8")
    assert load_camera_views(path) == [DEFAULT_VIEW for _ in range(VIEW_SLOTS)]


def test_non_dict_json_returns_defaults(tmp_path: Path) -> None:
    path = tmp_path / "prefs.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert load_camera_views(path) == [DEFAULT_VIEW for _ in range(VIEW_SLOTS)]


def test_roundtrip_official_keys(tmp_path: Path) -> None:
    path = tmp_path / "prefs.json"
    views = [(280.0, 40.0), (300.0, 35.0), (140.0, 20.0), (350.0, 50.0)]
    save_camera_views(views, path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    # 官方键名直源（MechCmd2.cpp:1359/1363 同名）
    assert payload["View0Zoom"] == 280.0 and payload["View0Tilt"] == 40.0
    assert payload["View3Zoom"] == 350.0 and payload["View3Tilt"] == 50.0
    assert load_camera_views(path) == views


def test_partial_keys_fill_defaults(tmp_path: Path) -> None:
    path = tmp_path / "prefs.json"
    path.write_text(json.dumps({"View2Zoom": 140.0}), encoding="utf-8")
    views = load_camera_views(path)
    assert views[2] == (140.0, DEFAULT_VIEW[1])  # Tilt 缺键回官方缺省
    assert views[0] == DEFAULT_VIEW and views[1] == DEFAULT_VIEW
    assert views[3] == DEFAULT_VIEW
