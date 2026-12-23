"""H3 战术指令集扩全 e2e 用户旅程（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H3）。

真实旅程复演（dummy 驱动 + handle_event/run_frame 全链）：PageDown 停机 → 右键移动
拒绝 → PageUp 恢复；End 弹射 → Fall 残骸免 deathscream；右键可占领建筑 → 驻留
captured + 事件；ALT+K 传感器脉冲 → 区域内敌方 blip 显形；CTRL+SHIFT+W 撤离 →
抵达边缘离场。截图留痕（docs/assets/uat_h3/）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import FireMode
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleObject

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_h3"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top")
    import pathlib

    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    return built


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, f"{SHOT_DIR}/{name}.png")


def _player_id(game: main_module.Game) -> str:
    return next(uid for uid, m in game.service.mechs.items() if m.faction.value == "player")


def _right_click(game: main_module.Game, pos: tuple[int, int]) -> None:
    # R4：右键指令 UP 派发（拖拽=相机旋转、未拖=指令——真实点击 DOWN+UP 语义）。
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=3))
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=3))


def _hold_enemy_fire(game: main_module.Game) -> None:
    """敌方火力静默（旅程隔离：只验指令链本身，防被动减员污染断言）。"""
    for m in game.service.mechs.values():
        if m.faction.value == "enemy":
            m.fire_mode = FireMode.HOLD


def test_power_down_up_journey(game: main_module.Game) -> None:
    """停机旅程：PageDown → 停机 → 右键移动被拒 → PageUp → 移动恢复（原版
    KEY_NEXT/KEY_PRIOR powerDown/powerUp 直源——Mac 无小键盘用翻页键）。"""
    _hold_enemy_fire(game)
    uid = _player_id(game)
    game.service.selected_ids = [uid]
    mech = game.service.mechs[uid]
    main_module.handle_event(game, _keydown(pygame.K_PAGEDOWN))
    assert mech.powered_down is True
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h3_power_down")
    _right_click(game, (int(mech.x) + 100, int(mech.y)))
    assert mech.move_target is None, "停机后右键移动被拒失败"
    main_module.handle_event(game, _keydown(pygame.K_PAGEUP))
    assert mech.powered_down is False
    _right_click(game, (int(mech.x) + 100, int(mech.y)))
    assert mech.move_target is not None, "启机后移动未恢复"
    main_module.run_frame(game, 1 / 60)


def test_eject_journey(game: main_module.Game) -> None:
    """弹射旅程：End → 驾驶员离机（机体 CT 全毁走 Fall 残骸链路）→ 击杀扫描
    免 deathscream（官方 eject 后机体就地残骸语义同构）。"""
    _hold_enemy_fire(game)
    uid = _player_id(game)
    game.service.selected_ids = [uid]
    mech = game.service.mechs[uid]
    events: list[tuple[str, dict]] = []
    inner = game.service.combat_hook
    assert inner is not None

    def hook(kind: str, payload: dict) -> None:
        events.append((kind, payload))
        inner(kind, payload)

    game.service.combat_hook = hook
    main_module.handle_event(game, _keydown(pygame.K_END))
    assert mech.ejected is True
    assert mech.alive is False
    for _ in range(120):  # Fall 1s（60 帧）+ 余量
        main_module.run_frame(game, 1 / 60)
        if not mech.falling and mech.fall_elapsed_s >= 1.0:
            break
    _shot(game, "h3_eject_fall")
    screams = [e for k, e in events if k == "radio" and e["event"] == "deathscream" and e["unit_id"] == uid]
    assert screams == [], "弹射驾驶员不应播报 deathscream"


def test_capture_journey(game: main_module.Game) -> None:
    """占领旅程：布置可占领建筑 → 右键建筑 → CAPTURE 指令 → 单位进驻 tile 驻留
    → captured 置位 + object_captured 事件（missiongui.cpp 占领语义直源）。"""
    _hold_enemy_fire(game)
    uid = _player_id(game)
    game.service.selected_ids = [uid]
    mech = game.service.mechs[uid]
    obj = BattleObject(index=90, x=mech.x + 64.0, y=mech.y, captureable=True)  # 东移 2 tile
    game.service.add_object(obj)
    events: list[tuple[str, dict]] = []
    inner = game.service.combat_hook
    assert inner is not None

    def hook(kind: str, payload: dict) -> None:
        events.append((kind, payload))
        inner(kind, payload)

    game.service.combat_hook = hook
    _right_click(game, (int(obj.x), int(obj.y)))
    assert game.dispatcher.order_log[-1].order_type is main_module.OrderType.CAPTURE
    for _ in range(200):  # 64px ≈ 0.7s + 驻留判定
        main_module.run_frame(game, 1 / 60)
        if obj.captured:
            break
    assert obj.captured is True, "驻留后未占领"
    assert any(k == "object_captured" for k, _e in events)
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h3_capture")


def test_sensor_strike_blips_journey(game: main_module.Game) -> None:
    """传感器打击旅程：ALT+K 键入脉冲（原版小键盘 ÷）+ 敌区直入脉冲 → 8s 计时
    存续、渲染层区域内敌方黄点 blip 显形（截图目检）。"""
    _hold_enemy_fire(game)
    enemy = next(m for m in game.service.mechs.values() if m.faction.value == "enemy")
    main_module.handle_event(game, _keydown(pygame.K_k, pygame.KMOD_ALT))  # 鼠标缺省 (0,0) → 左上脉冲
    assert len(game.service.sensor_strikes) == 1
    game.service.sensor_strike((enemy.x, enemy.y))  # 敌区脉冲（blip 显形供截图目检）
    assert len(game.service.sensor_strikes) == 2
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h3_sensor_blips")
    for _ in range(600):  # 8s ≈ 480 帧 + 余量：脉冲全部耗尽出列
        main_module.run_frame(game, 1 / 60)
        if not game.service.sensor_strikes:
            break
    assert game.service.sensor_strikes == []


def test_withdraw_journey(game: main_module.Game) -> None:
    """撤离旅程：CTRL+SHIFT+W → 移向最近地图边缘 → 抵达离场（withdrawn_units
    保留不结算）——途中开跑档（SHIFT+SPACE）加速收口。"""
    _hold_enemy_fire(game)
    uid = _player_id(game)
    game.service.selected_ids = [uid]
    mech = game.service.mechs[uid]
    main_module.handle_event(game, _keydown(pygame.K_w, pygame.KMOD_CTRL | pygame.KMOD_SHIFT))
    assert mech.withdrawing is True
    assert mech.move_target is not None
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h3_withdraw_march")
    main_module.handle_event(game, _keydown(pygame.K_SPACE, pygame.KMOD_SHIFT))  # 跑档加速
    assert game.run_mode is True
    for _ in range(2000):  # 1.5×96px/s：最坏 ~12.5s/1.5 ≈ 500 帧（余量收口）
        main_module.run_frame(game, 1 / 60)
        if uid not in game.service.mechs:
            break
    assert uid not in game.service.mechs, "抵达边缘未离场"
    assert game.service.withdrawn_units[uid] is mech
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h3_withdraw_gone")


def test_uat_screenshot_sizes(game: main_module.Game) -> None:
    """截图子门禁尺寸校验（五张全量目检人工复核）。"""
    for name in ("h3_power_down", "h3_eject_fall", "h3_capture", "h3_sensor_blips", "h3_withdraw_march"):
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
