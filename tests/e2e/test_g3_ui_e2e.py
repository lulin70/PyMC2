"""G3 界面补全 e2e 用户旅程（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G3）。

真实旅程复演（dummy 驱动 + handle_event 全链）：H 帮助开/任意键关、Ctrl+1 建
编队 → 底栏槽位、P 百科进/导航/ESC 退、选项屏调音量落盘；截图留痕
（docs/assets/uat_g3/——截图子门禁）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.options_menu import draw_options_menu
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_g3"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top")
    return built


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, f"{SHOT_DIR}/{name}.png")


def test_keyboard_ref_journey(game: main_module.Game) -> None:
    """H 键旅程：battle 态 → H 开浮层 → run_frame 绘制 → 任意键关 → 战斗输入恢复。"""
    assert game.show_keyboard_ref is False
    main_module.handle_event(game, _keydown(main_module.KEYBOARD_REF_KEY))
    assert game.show_keyboard_ref is True
    main_module.run_frame(game, 1 / 60)  # 渲染尾叠加（正常态）
    _shot(game, "g3_keyboard_ref")
    main_module.handle_event(game, _keydown(pygame.K_f))  # 任意键关闭（消费 f，不触发火力姿态）
    assert game.show_keyboard_ref is False
    assert game.service.get(next(iter(game.service.mechs))) is not None  # 战局无损


def test_force_group_bar_journey(game: main_module.Game) -> None:
    """Ctrl+1 建队旅程：formations 落账 → 底栏槽位 1 出现 → 成员阵亡灰显语义。"""
    units = [m for m in game.service.mechs.values() if m.faction.value == "player"]
    game.service.selected_ids = [m.id for m in units]
    main_module.handle_event(game, _keydown(pygame.K_1, pygame.KMOD_CTRL))  # 官方 cameraAssign 同款 Ctrl+数字
    assert 1 in game.formations and game.formations[1] == [m.id for m in units]
    main_module.run_frame(game, 1 / 60)
    _shot(game, "g3_force_group_bar")
    victim = next(iter(game.formations[1]))
    unit = game.service.get(victim)
    assert unit is not None
    unit.take_damage(10_000)  # 成员阵亡 → 槽位 0/2 灰显（数据驱动重绘）
    assert unit.alive is False
    main_module.run_frame(game, 1 / 60)
    _shot(game, "g3_force_group_bar_casualty")


def test_mechlopedia_journey(game: main_module.Game) -> None:
    """P 键旅程：进百科 → 名册导航 → ESC 退战斗态；战局推进挂起（roster 同款）。"""
    main_module.handle_event(game, _keydown(main_module.MECHLOPEDIA_KEY))
    assert game.screen_state == "mechlopedia"
    assert game.mechlopedia is not None
    assert game.mechlopedia.unit is not None  # 名册 = 参战单位全量
    first_id = str(game.mechlopedia.unit.id)
    main_module.handle_event(game, _keydown(pygame.K_DOWN))  # 名册导航
    assert str(game.mechlopedia.unit.id) != first_id
    main_module.run_frame(game, 1 / 60)
    _shot(game, "g3_mechlopedia")
    tick_frames = game.frames
    main_module.run_frame(game, 1 / 60)
    assert game.frames == tick_frames + 1  # 百科态战斗分支不推进（frames 单步——roster 同款语义）
    main_module.handle_event(game, _keydown(pygame.K_ESCAPE))
    assert game.screen_state == "battle" and game.mechlopedia is None


def test_options_volume_journey(game: main_module.Game, monkeypatch: pytest.MonkeyPatch) -> None:
    """选项屏旅程（菜单项 + 音量调节落盘）：菜单第三项 → options；RIGHT 调节 →
    AudioBus 即时生效 + save_volumes 落盘；ESC 返回。"""
    saved: list[tuple[float, float]] = []
    monkeypatch.setattr(main_module, "load_volumes", lambda path=None: (0.5, 0.6))
    monkeypatch.setattr(main_module, "save_volumes", lambda m, b, path=None: saved.append((m, b)))
    from pymc2.presentation.main_menu import MainMenuState

    menu = MainMenuState()
    menu.handle(_keydown(pygame.K_DOWN), (100, 100), 40)
    menu.handle(_keydown(pygame.K_DOWN), (100, 100), 40)
    assert menu.handle(_keydown(pygame.K_RETURN), (100, 100), 40) == "options"  # 第三项激活
    # 选项屏循环：RIGHT ×2 → music 0.5→0.7（每次落盘）→ ESC 返回
    pygame.event.post(_keydown(pygame.K_RIGHT))
    pygame.event.post(_keydown(pygame.K_RIGHT))
    pygame.event.post(_keydown(pygame.K_ESCAPE))
    volume_calls: list[tuple[float, float]] = []

    class FakeAudio:
        def set_volumes(self, music: float, betty: float) -> None:
            volume_calls.append((music, betty))

    assert main_module._run_options(game.screen, pygame.time.Clock(), FakeAudio()) is True  # type: ignore[arg-type]
    assert saved == [(0.6, 0.6), (0.7, 0.6)], "音量调节未逐步落盘（prefs 官方键）"
    assert volume_calls == [(0.6, 0.6), (0.7, 0.6)], "AudioBus 未即时生效"
    # 截图：音量中段态
    state = main_module.OptionsMenuState(0.7, 0.6)
    state.move(1)  # Betty 行选中
    draw_options_menu(pygame.display.get_surface(), state)
    _shot(game, "g3_options")


def test_uat_screens_sizes(game: main_module.Game) -> None:
    """截图子门禁尺寸校验（四张全量目检人工复核）。"""
    for name in (
        "g3_keyboard_ref",
        "g3_force_group_bar",
        "g3_force_group_bar_casualty",
        "g3_mechlopedia",
        "g3_options",
    ):
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
