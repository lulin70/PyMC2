"""F-B 相机视图预设 e2e（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-B）。

官方语义复演（true3d）：CTRL+F2-F5 赋槽 = 当前 altitude/pitch 写槽并落盘
prefs（missiongui.cpp:2371-2400 cameraAssign + MechCmd2.cpp:1359-1389 prefs
键）；F2-F5 召回 = Camera::setCameraView（altitude/pitch 恢复）。prefs 路径
monkeypatch 到 tmp（组合根 load_camera_views 走模块全局——调用时取值）。"""

from __future__ import annotations

import json
from pathlib import Path

import pygame
import pytest

import pymc2.infrastructure.prefs as prefs_module
import pymc2.main as main_module
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


@pytest.fixture()
def prefs_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "prefs.json"
    monkeypatch.setattr(prefs_module, "PREFS_PATH", path)
    return path


@pytest.fixture()
def game(prefs_path: Path) -> main_module.Game:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    return main_module.create_game(screen, projection="true3d")


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def test_assign_persists_and_recall_restores(game: main_module.Game, prefs_path: Path) -> None:
    assert isinstance(game.renderer, Renderer3D)
    camera = game.renderer._camera
    # 造一个非缺省视图并赋槽 0（CTRL+F2）
    camera.altitude = 220.0
    camera.pitch_deg = 55.0
    main_module.handle_event(game, _keydown(pygame.K_F2, mod=pygame.KMOD_CTRL))
    # 落盘：官方键名直源
    payload = json.loads(prefs_path.read_text(encoding="utf-8"))
    assert payload["View0Zoom"] == pytest.approx(camera.altitude)
    assert payload["View0Tilt"] == pytest.approx(camera.pitch_deg)
    # 移走视图（滚轮拉远数帧），F2 召回应恢复 altitude/pitch
    for _ in range(6):
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(600, 400), button=5))
    assert camera.altitude != 220.0 or camera.pitch_deg != 55.0
    main_module.handle_event(game, _keydown(pygame.K_F2))
    assert camera.altitude == pytest.approx(220.0)
    assert camera.pitch_deg == pytest.approx(55.0)


def test_startup_loads_saved_views(game: main_module.Game, prefs_path: Path) -> None:
    # 赋槽 1 落盘后重开一局：组合根 load_camera_views 读回（缺省→持久化迁移）
    main_module.handle_event(game, _keydown(pygame.K_F3, mod=pygame.KMOD_CTRL))
    saved = game.camera_views[1]
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    rebuilt = main_module.create_game(screen, projection="true3d")
    assert rebuilt.camera_views[1] == saved


def test_classic_renderer_ignores_view_keys(game: main_module.Game) -> None:
    # classic 渲染器无 3D 眼——F2 静默忽略（不崩、不落盘）
    classic = main_module.create_game(game.screen, projection="top")
    assert not isinstance(classic.renderer, Renderer3D)
    main_module.handle_event(classic, _keydown(pygame.K_F2, mod=pygame.KMOD_CTRL))
    assert classic.camera_views[0] == (300.0, 35.0)  # 官方缺省槽未被污染
