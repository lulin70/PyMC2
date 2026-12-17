"""G1 任务内容系统 e2e 用户旅程（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G1）。

真实用户旅程复演（top 投影 + dummy 驱动）：脚本动作触发 → 战斗编排 → 渲染/音频
消费全程走真实链路（非孤儿契约），并截图留痕（docs/assets/uat_g1/——截图子门禁）：

1. 天气：脚本 set_weather(rain) → 雨幕像素探针 + 截图；
2. 雷场：脚本 add_minefield → 键盘移动入雷区 → hull 下降 + hittingmines 无线电；
3. 炮击：脚本 artillery_strike → 落弹 impact + 目标受损 + 烟尘特效截图；
4. 门：脚本 spawn_gate → 接近开启/穿过/离开闭合 + 关闭/开启双截图；
5. 无线电：键盘编队移动 → acknowledge 无线电事件经 combat_hook 分发。
"""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.mission_systems import GATE_OPEN_RADIUS_PX, TILE_SIZE
from pymc2.domain.scripting.mission_script import ScriptContext
from pymc2.domain.scripting.trigger import TriggerAction, apply_action
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = Path("docs/assets/uat_g1")
RAIN_COLOR = (170, 190, 220)
GATE_CLOSED_COLOR = (110, 72, 40)


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    pygame.display.set_mode(SCREEN_SIZE)
    built = main_module.create_game(pygame.display.get_surface(), projection="top")
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    return built


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, str(SHOT_DIR / f"{name}.png"))


def _action(battle: object, kind: str, params: dict) -> None:
    apply_action(TriggerAction(kind, params), ScriptContext(battle=battle))  # type: ignore[arg-type]


def _player(game: main_module.Game):
    return next(m for m in game.service.mechs.values() if m.faction.value == "player")


def _enemy(game: main_module.Game):
    return next(m for m in game.service.mechs.values() if m.faction.value == "enemy")


def _center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE + 16.0, tile[1] * TILE_SIZE + 16.0)


def _count_color(screen: pygame.Surface, color: tuple[int, int, int]) -> int:
    w, h = screen.get_size()
    return sum(1 for x in range(0, w, 4) for y in range(0, h, 4) if screen.get_at((x, y))[:3] == color)


def test_weather_rain_journey(game: main_module.Game) -> None:
    """clear 基线 → 脚本 set_weather(rain) → 雨幕渲染（像素探针 + 截图）→ 复位。"""
    unit = _player(game)
    game.camera.x = unit.x - SCREEN_SIZE[0] / 2
    game.camera.y = unit.y - SCREEN_SIZE[1] / 2
    main_module.run_frame(game, 1 / 60)
    clear_count = _count_color(game.screen, RAIN_COLOR)
    _action(game.service, "set_weather", {"mode": "rain"})
    for _ in range(5):
        main_module.run_frame(game, 1 / 60)
    rain_count = _count_color(game.screen, RAIN_COLOR)
    assert game.service.systems.weather == "rain"
    assert rain_count > 20, f"雨幕未渲染（rain={rain_count}, clear={clear_count}）"
    assert rain_count > clear_count * 4
    _shot(game, "g1_weather_rain")
    _action(game.service, "set_weather", {"mode": "clear"})
    main_module.run_frame(game, 1 / 60)
    assert game.service.systems.weather == "clear"


def test_minefield_journey(game: main_module.Game) -> None:
    """脚本 add_minefield → 键盘编队移动入雷区 → hull 下降 + hittingmines 无线电。

    布局钉（create_m2_battle）：px-01(6,10)/px-02(8,10)/ex-01(18,10)，hull 100
    ——雷场 2 雷（40 伤）留存活余量；px-02 站位 tile 8 同雷区（站立即触发，单雷
    单发语义并行验证）。"""
    unit = _player(game)  # px-01 (6,10)
    game.service.selected_ids = [unit.id]
    start_tile = unit.tile
    rect = [start_tile[0] + 1, start_tile[1], start_tile[0] + 2, start_tile[1]]  # 前进路径 2 雷
    _action(game.service, "add_minefield", {"rect": rect})
    assert len(game.service.systems.mine_tiles) == 2
    main_module.run_frame(game, 1 / 60)
    _shot(game, "g1_minefield_armed")
    hull_before = unit.hull
    events: list[tuple[str, dict]] = []
    inner = game.service.combat_hook
    assert inner is not None

    def hook(kind: str, payload: dict) -> None:
        events.append((kind, payload))
        inner(kind, payload)

    game.service.combat_hook = hook
    main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT))  # 前进 5 格
    for _ in range(240):
        main_module.run_frame(game, 1 / 60)
        if unit.hull < hull_before:
            break
    assert unit.tile[0] > start_tile[0], "编队移动未推进"
    assert unit.hull < hull_before, "穿越雷区未触雷"
    mine_radio = [p["unit_id"] for k, p in events if k == "radio" and p.get("event") == "hittingmines"]
    assert unit.id in mine_radio, "触雷未发 hittingmines 无线电"
    assert all(not armed for armed in game.service.systems.mine_tiles.values())  # 单雷单发耗尽
    _shot(game, "g1_minefield_crossed")


def test_artillery_journey(game: main_module.Game) -> None:
    """脚本 artillery_strike → 延时落弹 → 目标受损 + impact 事件 + 烟尘截图。"""
    target = _enemy(game)
    _action(
        game.service, "artillery_strike", {"x": target.x, "y": target.y, "shells": 6, "delay": 0.0, "interval": 0.05}
    )
    assert len(game.service.systems.strikes) == 1
    game.camera.x = target.x - SCREEN_SIZE[0] / 2
    game.camera.y = target.y - SCREEN_SIZE[1] / 2
    events: list[tuple[str, dict]] = []
    inner = game.service.combat_hook
    assert inner is not None

    def hook(kind: str, payload: dict) -> None:
        events.append((kind, payload))
        inner(kind, payload)

    game.service.combat_hook = hook
    hull_before = target.hull
    mid_shot = False
    for _ in range(90):
        main_module.run_frame(game, 1 / 60)
        if not mid_shot and any(k == "impact" for k, _ in events):
            mid_shot = True
            _shot(game, "g1_artillery_barrage")  # 弹着帧烟尘
    assert mid_shot, "炮击未落弹（无 impact 事件）"
    assert target.alive is False or target.hull < hull_before, "落弹半径内目标未受损"
    impacts = [p for k, p in events if k == "impact" and p.get("location") is None]
    assert impacts, "炮击落弹未发 impact（区域伤害口径）"
    assert game.service.systems.strikes == []  # 弹幕收口出列


def test_gate_journey(game: main_module.Game) -> None:
    """脚本 spawn_gate → 关闭实心渲染 → 接近开启 → 穿过 → 离开闭合（gate.cpp 全旅程）。

    布局钉：px-01(6,10) 向**左**行进（px-02 占 (8,10) 右路）；门 tile (2,10)
    距 4 tile > OpenRadius → 出生关闭；相机恒 (0,0)（map 宽=屏宽钳制）→
    像素探针直接用世界坐标。"""
    unit = _player(game)
    gate_tile = (unit.tile[0] - 4, unit.tile[1])  # (2,10)
    _action(game.service, "spawn_gate", {"tiles": [list(gate_tile)]})
    gate = game.service.systems.gates[0]
    assert gate.opened is False
    main_module.run_frame(game, 1 / 60)
    gx, gy = _center(gate_tile)
    assert game.screen.get_at((int(gx), int(gy)))[:3] == GATE_CLOSED_COLOR  # 关闭门实心渲染
    _shot(game, "g1_gate_closed")
    # 接近（≤ OpenRadius）→ 开启
    unit.move_to(gx + GATE_OPEN_RADIUS_PX - 32.0, unit.y)
    for _ in range(120):
        main_module.run_frame(game, 1 / 60)
        if gate.opened:
            break
    assert gate.opened is True, "接近门未开启（OpenRadius）"
    main_module.run_frame(game, 1 / 60)
    _shot(game, "g1_gate_open")
    # 穿过开启门 tile → 离开半径 → 自动闭合
    unit.move_to(gx - GATE_OPEN_RADIUS_PX - 64.0, unit.y)
    passed = False
    for _ in range(300):
        main_module.run_frame(game, 1 / 60)
        passed = passed or unit.tile[0] < gate_tile[0]
        if passed and not gate.opened:
            break
    assert passed, "开启门未通行"
    assert gate.opened is False, "离开后门未闭合"
    _shot(game, "g1_gate_closed_again")


def test_formation_move_acknowledge_radio_journey(game: main_module.Game) -> None:
    """键盘编队移动 → 段首 acknowledge 无线电（radio.cpp per-warrior 语义）。"""
    unit = _player(game)
    game.service.selected_ids = [unit.id]
    events: list[tuple[str, dict]] = []
    inner = game.service.combat_hook
    assert inner is not None

    def hook(kind: str, payload: dict) -> None:
        events.append((kind, payload))
        inner(kind, payload)

    game.service.combat_hook = hook
    main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT))
    main_module.run_frame(game, 1 / 60)  # radio 事件 tick 尾经 combat_hook 分发（入队 → 下帧 drain）
    radios = [p for k, p in events if k == "radio"]
    assert any(p.get("event") == "acknowledge" for p in radios), "编队移动未发 acknowledge"
    assert radios[0]["pilot"] >= 1 and radios[0]["unit_id"] == unit.id  # per-warrior 频道映射
    main_module.run_frame(game, 1 / 60)
    _shot(game, "g1_formation_move")
