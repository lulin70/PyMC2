"""W11 Mac 画面包钉测：键位重映射（keymap prefs 持久化 + 冲突检测）+
窗口偏好（prefs.cpp:183-191 官方键直源）+ 选项屏画质/热键页状态机 +
set_mode 高 DPI 容错路径。

官方直源锚点：prefs.cpp:183-191 ResolutionX/ResolutionY/FullScreen 键名；
main.py 现行缺省键（WASD/F/Q）= keymap DEFAULT_BINDINGS 直源。测试零官方
资产零真 prefs 入库（tmp_path 显式路径）。"""

from __future__ import annotations

import json
from pathlib import Path

import pygame
import pytest

from pymc2.infrastructure.keymap import (
    BINDINGS,
    DEFAULT_BINDINGS,
    REBINDABLE_ACTIONS,
    key_by_name,
    key_label,
    key_name,
    load_key_bindings,
    set_binding,
)
from pymc2.infrastructure.prefs import load_window_prefs, save_window_prefs
from pymc2.presentation.options_menu import OptionsMenuState, handle_options_event


@pytest.fixture(autouse=True)
def _pygame_init():
    pygame.init()
    pygame.display.set_mode((320, 240))
    yield
    pygame.quit()
    # BINDINGS 单例隔离：测试改绑后恢复缺省（防用例间串扰）。
    BINDINGS.clear()
    BINDINGS.update(DEFAULT_BINDINGS)


class TestKeymap:
    """W11 键位重映射钉测（main.py 现行缺省直源 + prefs 持久化往返）。"""

    def test_defaults_match_main_constants(self) -> None:
        # 缺省 = main.py 现行键位直源（WASD 四向 + F 开火 + Q 托管）
        assert BINDINGS["move_up"] == pygame.K_w
        assert BINDINGS["move_down"] == pygame.K_s
        assert BINDINGS["move_left"] == pygame.K_a
        assert BINDINGS["move_right"] == pygame.K_d
        assert BINDINGS["fire_mode"] == pygame.K_f
        assert BINDINGS["auto_command"] == pygame.K_q
        assert len(REBINDABLE_ACTIONS) == 6

    def test_key_name_roundtrip(self) -> None:
        # 存档名往返（key_name → key_by_name 字母域）
        for action in REBINDABLE_ACTIONS:
            name = key_name(BINDINGS[action])
            assert name.startswith("K_")
            assert key_by_name(name) == BINDINGS[action]
        assert key_by_name("K_bogus") is None  # 字母域外/未知名 → None（档容错）

    def test_load_bindings_merge_and_tolerate(self, tmp_path: Path) -> None:
        # 档内合法键 merge + 未知名/未知动作跳过（损坏档缺省零改动）
        path = tmp_path / "prefs.json"
        path.write_text(
            json.dumps({"KeyBindings": {"fire_mode": "K_r", "auto_command": "??", "ghost": "K_x"}}), encoding="utf-8"
        )
        load_key_bindings(path)
        assert BINDINGS["fire_mode"] == pygame.K_r  # 合法覆写
        assert BINDINGS["auto_command"] == pygame.K_q  # 未知名 → 缺省保留
        path.write_text("{{bad", encoding="utf-8")
        load_key_bindings(path)  # 损坏档不炸
        assert BINDINGS["fire_mode"] == pygame.K_r  # 已载入态不回滚

    def test_set_binding_conflict_and_success(self, tmp_path: Path) -> None:
        path = tmp_path / "prefs.json"
        assert set_binding("fire_mode", pygame.K_q, path) == "auto_command"  # 同键占用 → 冲突
        assert BINDINGS["fire_mode"] == pygame.K_f  # 冲突不落绑
        assert set_binding("fire_mode", pygame.K_UP, path) == "arrow"  # 箭头组固定
        assert set_binding("fire_mode", pygame.K_1, path) == "invalid"  # 字母域外
        assert set_binding("fire_mode", pygame.K_r, path) is None  # 成功
        assert BINDINGS["fire_mode"] == pygame.K_r  # 单例原地更新（即时生效）
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["KeyBindings"]["fire_mode"] == "K_r"  # 落盘
        assert "MusicVolume" not in payload  # 键位节独立（其他键零扰动）

    def test_load_bindings_roundtrip(self, tmp_path: Path) -> None:
        # 落盘 → 重读 → 单例恢复（重启生效链路）
        path = tmp_path / "prefs.json"
        set_binding("auto_command", pygame.K_z, path)
        BINDINGS["auto_command"] = pygame.K_q  # 模拟重启回缺省
        load_key_bindings(path)
        assert BINDINGS["auto_command"] == pygame.K_z


class TestWindowPrefs:
    """W11 窗口偏好钉测（prefs.cpp:183-191 官方键名直源）。"""

    def test_roundtrip(self, tmp_path: Path) -> None:
        path = tmp_path / "prefs.json"
        save_window_prefs(1280, 720, True, path)
        assert load_window_prefs(path) == (1280, 720, True)

    def test_missing_file_defaults(self, tmp_path: Path) -> None:
        assert load_window_prefs(tmp_path / "absent.json") == (1280, 720, False)

    def test_illegal_resolution_clamped(self, tmp_path: Path) -> None:
        # 非三档分辨率 → 缺省 1280×720（布局画布硬编码保护）
        path = tmp_path / "prefs.json"
        path.write_text(json.dumps({"ResolutionX": 640, "ResolutionY": 480, "FullScreen": True}), encoding="utf-8")
        width, height, full = load_window_prefs(path)
        assert (width, height) == (1280, 720) and full is True

    def test_coexists_with_volumes(self, tmp_path: Path) -> None:
        # 与音量/键位键读改写并存（W11 前存量键零扰动）
        path = tmp_path / "prefs.json"
        path.write_text(json.dumps({"MusicVolume": 0.5}), encoding="utf-8")
        save_window_prefs(1280, 720, True, path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["MusicVolume"] == 0.5 and payload["FullScreen"] is True

    def test_key_label_display(self) -> None:
        # 选项屏热键页显示名（pygame.key.name 大写化）
        assert key_label(pygame.K_w) == "W"
        assert key_label(pygame.K_f) == "F"


class TestOptionsW11:
    """W11 选项屏画质/热键页状态机钉测。"""

    def test_graphics_tab_fullscreen_toggle(self) -> None:
        state = OptionsMenuState(0.5, 0.5)
        state.full_screen = False
        state.selected_tab = 0
        result = handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert result == "display_changed" and state.full_screen is True
        result = handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_LEFT))
        assert result == "display_changed" and state.full_screen is False

    def test_hotkeys_tab_rebind_flow(self, tmp_path: Path) -> None:
        # ENTER 进入监听 → 新键落绑（BINDINGS 即时生效）→ 结果提示；落盘走
        # tmp_path（bind_path 注入——写真档会污染 test_main_smoke 真链路）。
        state = OptionsMenuState(0.5, 0.5)
        state.bind_path = tmp_path / "prefs.json"
        state.selected_tab = 3
        handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert state.rebinding == REBINDABLE_ACTIONS[0]  # move_up 监听态
        result = handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_t))
        assert result == "bindings_changed"
        assert BINDINGS["move_up"] == pygame.K_t  # 单例原地更新
        assert "已生效" in state.bind_message
        assert json.loads((tmp_path / "prefs.json").read_text(encoding="utf-8"))["KeyBindings"]["move_up"] == "K_t"

    def test_hotkeys_tab_conflict_message(self) -> None:
        # 冲突键 → 不落绑 + 提示态（W 键已被 move_up 占用）——监听态不落盘零污染
        state = OptionsMenuState(0.5, 0.5)
        state.selected_tab = 3
        state.hotkey_selected = 4  # fire_mode
        handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_w)) is None
        assert BINDINGS["fire_mode"] == pygame.K_f  # 冲突不落绑
        assert "冲突" in state.bind_message

    def test_hotkeys_tab_esc_cancels_rebind(self) -> None:
        # 监听态 ESC → 取消（不返回 back、不改绑定）
        state = OptionsMenuState(0.5, 0.5)
        state.selected_tab = 3
        handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        result = handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
        assert result is None and state.rebinding is None

    def test_hotkeys_tab_arrow_rejected(self) -> None:
        # 箭头键组固定保留（防失联）——提示态不落绑
        state = OptionsMenuState(0.5, 0.5)
        state.selected_tab = 3
        handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP)) is None
        assert "固定保留" in state.bind_message


class TestSetModeHighDpi:
    """W11 set_mode 高 DPI 容错路径（dummy driver 下 SCALED 不可用 → 回退）。

    main() 容错同口径：SCALED set_mode 抛错 → 普通窗口回退——本类直证
    容错前提（SCALED 可能抛 pygame.error）+ 回退路径可行。"""

    def test_scaled_or_plain_fallback(self) -> None:
        try:
            screen = pygame.display.set_mode((1280, 720), pygame.SCALED)
        except pygame.error:
            screen = pygame.display.set_mode((1280, 720))  # 容错回退（main() 同口径）
        assert screen.get_size() == (1280, 720)  # 逻辑分辨率恒定（布局零改动）
