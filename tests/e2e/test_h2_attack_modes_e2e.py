"""H2 攻击模式键组 e2e 用户旅程（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H2）。

真实旅程复演（dummy 驱动 + handle_event 全链）：ALT+S 短程模式 → 右键敌（射程
层拒绝保持模式）→ ALT+L 远程开火收口；ALT+8 瞄准头 → 右键 → 指令携带部位；ALT+U
空袭 → 右键弹着区 → G1 炮击落弹伤害；截图留痕（docs/assets/uat_h2/）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech_chassis import MechLocation
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_h2"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top")
    return built


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, f"{SHOT_DIR}/{name}.png")


def _enemy(game: main_module.Game):
    return next(m for m in game.service.mechs.values() if m.faction.value == "enemy")


def _right_click(game: main_module.Game, pos: tuple[int, int]) -> None:
    # R4：右键指令 UP 派发（拖拽=相机旋转、未拖=指令——真实点击 DOWN+UP 语义）。
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=3))
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=3))


def test_attack_mode_range_reject_then_long_hit(game: main_module.Game) -> None:
    """短程模式旅程：ALT+S → 右键远敌（384px > ppc×1/3）→ 拒绝保持模式 → ALT+L →
    右键 → 远程指令收口（模式清除 + 弹丸在飞）。"""
    unit_id = next(iter(game.service.mechs))
    game.service.selected_ids = [unit_id]
    enemy = _enemy(game)
    alt = pygame.KMOD_ALT
    main_module.handle_event(game, _keydown(pygame.K_s, alt))
    assert game.attack_mode == "short"
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h2_mode_short_hint")  # 模式提示行（顶栏黄字）
    count_before = len(game.service.projectiles)  # 自动交战弹丸在飞（FREE 姿态）——基线计数
    _right_click(game, (int(enemy.x), int(enemy.y)))
    assert game.attack_mode == "short"  # 射程层不符 → 模式保持（原版 mState 等待语义）
    assert len(game.service.projectiles) == count_before  # 拒绝：右键未新增弹丸/指令
    shooter = game.service.get(unit_id)
    assert shooter is not None
    shooter.weapon.cd_remaining = 0.0  # 自动交战已消耗 CD——清零隔离（只验手动指令链）
    main_module.handle_event(game, _keydown(pygame.K_l, alt))
    assert game.attack_mode == "long"
    count_before = len(game.service.projectiles)
    _right_click(game, (int(enemy.x), int(enemy.y)))
    assert game.attack_mode is None  # 一次指令段收口
    assert len(game.service.projectiles) > count_before, "远程攻击未开火（384px ≤ 射程）"
    main_module.run_frame(game, 1 / 60)


def test_aim_head_order_carries_location(game: main_module.Game) -> None:
    """瞄准旅程：ALT+8（头）→ ALT+D 默认攻击 → 右键敌 → ATTACK_OBJECT 指令携带
    aim_location=HEAD（dispatcher 透传 fire_at——部位锁定）。"""
    unit_id = next(iter(game.service.mechs))
    game.service.selected_ids = [unit_id]
    enemy = _enemy(game)
    alt = pygame.KMOD_ALT
    main_module.handle_event(game, _keydown(pygame.K_8, alt))
    assert game.aim_mode is MechLocation.HEAD
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h2_aim_head_hint")
    main_module.handle_event(game, _keydown(pygame.K_d, alt))
    _right_click(game, (int(enemy.x), int(enemy.y)))
    assert game.aim_mode is None  # 一次消费
    order = game.dispatcher._order_log[-1]  # 指令日志（dispatcher 单点记录）
    assert order.order_type is main_module.OrderType.ATTACK_OBJECT
    assert order.aim_location is MechLocation.HEAD, "瞄准部位未随指令携带"
    main_module.run_frame(game, 1 / 60)


def test_airstrike_journey(game: main_module.Game) -> None:
    """空袭旅程：ALT+U → 右键敌区 → G1 炮击落弹 → 目标受损 + impact 事件。"""
    enemy = _enemy(game)
    alt = pygame.KMOD_ALT
    main_module.handle_event(game, _keydown(pygame.K_u, alt))
    assert game.airstrike_mode is True
    _right_click(game, (int(enemy.x), int(enemy.y)))
    assert game.airstrike_mode is False
    assert len(game.service.systems.strikes) == 1  # 弹幕入场（官方 sendAirstrike 同构近似）
    hull_before = enemy.hull
    events: list[tuple[str, dict]] = []
    inner = game.service.combat_hook
    assert inner is not None

    def hook(kind: str, payload: dict) -> None:
        events.append((kind, payload))
        inner(kind, payload)

    game.service.combat_hook = hook
    for _ in range(400):  # 6 弹 × interval 0.4 + delay 1.0 = 3.4s ≈ 205 帧（余量收口出列）
        main_module.run_frame(game, 1 / 60)
        if not game.service.systems.strikes:
            break
    assert enemy.alive is False or enemy.hull < hull_before, "空袭落弹未伤目标"
    assert any(k == "impact" for k, _ in events)
    assert game.service.systems.strikes == []  # 弹幕收口出列
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h2_airstrike_barrage")


def test_uat_screenshot_sizes(game: main_module.Game) -> None:
    """截图子门禁尺寸校验（三张全量目检人工复核）。"""
    for name in ("h2_mode_short_hint", "h2_aim_head_hint", "h2_airstrike_barrage"):
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
