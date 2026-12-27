"""官方 prefs 持久化（F-B，docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-B）。

MC2 源码对照（2026-12-17 实证）：

- 读侧 MechCmd2.cpp:1359-1389：prefsFile readIdFloat("View0Zoom"/"View0Tilt"..
  "View3Zoom"/"View3Tilt")，Zoom 缺省 1200wu（1200/4 = 300px）、Tilt 缺省槽
  35°——本模块沿用官方键名与缺省（JSON 版 prefsFile，~/.pymc2/prefs.json）；
- 写侧 missiongui.cpp:2371-2400 cameraAssign0-3（CTRL+F2-F5）：
  cameraZoom/cameraTilt = eye->cameraAltitude/getProjectionAngle——赋槽后落盘。
- 安全口径（security 条件）：路径固定 ~/.pymc2/ 白名单目录；损坏/非 dict/键缺失
  逐键回缺省不炸（旧档兼容 W8 缺键先例）。
"""

from __future__ import annotations

import json
from pathlib import Path

PREFS_PATH = Path.home() / ".pymc2" / "prefs.json"
DEFAULT_VIEW_ZOOM_PX = 300.0  # 1200wu ÷ 4（MechCmd2.cpp:1359 缺省直源）
DEFAULT_VIEW_TILT_DEG = 35.0  # 缺省槽俯仰（MechCmd2.cpp:1359-1389 同源）
VIEW_SLOTS = 4  # 官方 View0-3（missiongui.cpp cameraAssign0-3）
DEFAULT_VIEW = (DEFAULT_VIEW_ZOOM_PX, DEFAULT_VIEW_TILT_DEG)
# F-C 音量缺省（官方 prefs.cpp writeIdLong MusicVolume/BettyVolume 键名直源；
# 官方值域为整型滑条——本复刻存 0-1 浮点，键名对齐留痕）。
DEFAULT_MUSIC_VOLUME = 0.8
DEFAULT_BETTY_VOLUME = 0.9


def _view_key(slot: int, axis: str) -> str:
    """官方键名：View{N}Zoom / View{N}Tilt（MechCmd2.cpp:1359/1363 同名直源）。"""
    return f"View{slot}{axis}"


def load_camera_views(path: Path | None = None) -> list[tuple[float, float]]:
    """读四槽视图预设（zoom_px, tilt_deg）。缺档/损坏整档回缺省；键缺逐键独立
    回缺省（官方 readIdFloat 每键各自 fallback 语义，MechCmd2.cpp:1359-1389）。"""
    target = path or PREFS_PATH
    views: list[tuple[float, float]] = [DEFAULT_VIEW for _ in range(VIEW_SLOTS)]
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return views
    if not isinstance(data, dict):
        return views
    for slot in range(VIEW_SLOTS):
        zoom = data.get(_view_key(slot, "Zoom"))
        tilt = data.get(_view_key(slot, "Tilt"))
        if isinstance(zoom, (int, float)) and not isinstance(zoom, bool):
            views[slot] = (float(zoom), views[slot][1])
        if isinstance(tilt, (int, float)) and not isinstance(tilt, bool):
            views[slot] = (views[slot][0], float(tilt))
    return views


def save_camera_views(views: list[tuple[float, float]], path: Path | None = None) -> None:
    """写四槽视图预设（官方键名原样；读改写并存——不覆盖音量等既有键）。"""
    target = path or PREFS_PATH
    payload = _read_prefs(target)
    payload.update(_view_payload(views))
    _save_prefs(payload, target)


def _view_payload(views: list[tuple[float, float]]) -> dict[str, float]:
    payload: dict[str, float] = {}
    for slot, (zoom, tilt) in enumerate(views):
        payload[_view_key(slot, "Zoom")] = zoom
        payload[_view_key(slot, "Tilt")] = tilt
    return payload


def _read_prefs(path: Path | None) -> dict[str, object]:
    """读 prefs JSON（缺档/损坏回空 dict——消费方逐键取值）。"""
    target = path or PREFS_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_volumes(path: Path | None = None) -> tuple[float, float]:
    """读双音量 (music, betty)——官方 MusicVolume/BettyVolume 键；键缺/损坏逐键
    回缺省（readIdFloat 独立 fallback 语义同款）。"""
    data = _read_prefs(path)
    music = data.get("MusicVolume")
    betty = data.get("BettyVolume")
    music_v = float(music) if isinstance(music, (int, float)) and not isinstance(music, bool) else DEFAULT_MUSIC_VOLUME
    betty_v = float(betty) if isinstance(betty, (int, float)) and not isinstance(betty, bool) else DEFAULT_BETTY_VOLUME
    return (music_v, betty_v)


def save_volumes(music_volume: float, betty_volume: float, path: Path | None = None) -> None:
    """写双音量（与视图预设同文件并存——读改写不覆盖既有键）。"""
    target = path or PREFS_PATH
    payload = _read_prefs(target)
    payload["MusicVolume"] = music_volume
    payload["BettyVolume"] = betty_volume
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _save_prefs(payload: dict[str, object], path: Path | None) -> None:
    target = path or PREFS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# W11 窗口偏好（官方 prefs.cpp:183-191 键名直源：ResolutionX/ResolutionY/
# FullScreen）。MVP 逻辑分辨率固定 1280×720（布局硬编码零扰动），本节当前
# 只承载 FullScreen 布尔 + 分辨率档位（SCALED 物理上屏）；档位键存档备用。
WINDOW_WIDTH_PX = 1280
WINDOW_HEIGHT_PX = 720
DEFAULT_FULL_SCREEN = False
_RESOLUTION_CHOICES = (960, 540), (1280, 720), (1600, 900)  # ui_scale 0.75/1.0/1.25 档


def load_window_prefs(path: Path | None = None) -> tuple[int, int, bool]:
    """读窗口偏好 (width, height, full_screen)——官方键名直源；键缺/损坏逐键
    回缺省（readIdInt/readIdBoolean 独立 fallback 语义同款）。分辨率钳官方
    三档内（非法值 → 1280×720）。"""
    data = _read_prefs(path)
    width = data.get("ResolutionX")
    height = data.get("ResolutionY")
    full_screen = data.get("FullScreen")
    w = int(width) if isinstance(width, (int, float)) and not isinstance(width, bool) else WINDOW_WIDTH_PX
    h = int(height) if isinstance(height, (int, float)) and not isinstance(height, bool) else WINDOW_HEIGHT_PX
    if (w, h) not in _RESOLUTION_CHOICES:
        w, h = WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX
    return (w, h, bool(full_screen)) if isinstance(full_screen, bool) else (w, h, DEFAULT_FULL_SCREEN)


def save_window_prefs(width: int, height: int, full_screen: bool, path: Path | None = None) -> None:
    """写窗口偏好（官方键名原样；读改写并存——不覆盖音量/键位等既有键）。"""
    target = path or PREFS_PATH
    payload = _read_prefs(target)
    payload["ResolutionX"] = int(width)
    payload["ResolutionY"] = int(height)
    payload["FullScreen"] = bool(full_screen)
    _save_prefs(payload, target)
