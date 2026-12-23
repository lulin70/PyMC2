"""H4 右键后勤 e2e 用户旅程（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H4）。

真实旅程复演（dummy 驱动 + handle_event/run_frame 全链）：右键残骸 → 单位进驻 →
残骸回收离场 + RP 即时入账；右键维修站 → 驻留 → hull 恒速恢复至满；截图留痕
（docs/assets/uat_h4/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import FireMode
from pymc2.domain.entities.mech_chassis import MechLocation
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleObject
from pymc2.services.salvage_service import SALVAGE_BASE_RP

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_h4"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top")
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    return built


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, f"{SHOT_DIR}/{name}.png")


def _right_click(game: main_module.Game, pos: tuple[int, int]) -> None:
    # R4：右键指令 UP 派发（拖拽=相机旋转、未拖=指令——真实点击 DOWN+UP 语义）。
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=3))
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=3))


def _hold_enemy_fire(game: main_module.Game) -> None:
    """敌方火力静默 + 其他友军远置（旅程隔离：防占位阻挡与被动减员）。"""
    for m in game.service.mechs.values():
        if m.faction.value == "enemy":
            m.fire_mode = FireMode.HOLD
        elif m.faction.value == "player" and m.id != "px-01":
            m.x, m.y = 1000.0, 600.0  # 让开进驻路径（占位阻挡隔离）


def test_recover_journey(game: main_module.Game) -> None:
    """打捞旅程：敌方残骸 → 右键 → RECOVER 指令 → 单位进驻残骸 tile → 残骸离场 +
    object_recovered 事件 → RP 即时入账（战后 salvage 同式折算）。"""
    _hold_enemy_fire(game)
    uid = next(uid for uid, m in game.service.mechs.items() if m.faction.value == "player")
    game.service.selected_ids = [uid]
    player = game.service.mechs[uid]
    enemy = next(m for m in game.service.mechs.values() if m.faction.value == "enemy")
    enemy.x, enemy.y = player.x + 64.0, player.y  # 残骸贴近（2 tile 东）
    enemy.apply_damage(MechLocation.CT, enemy.chassis.total_integrity)
    events: list[tuple[str, dict]] = []
    inner = game.service.combat_hook
    assert inner is not None

    def hook(kind: str, payload: dict) -> None:
        events.append((kind, payload))
        inner(kind, payload)

    game.service.combat_hook = hook
    game.requisition_points = 500  # 战役路径回写（create_game 裸态 None）
    _right_click(game, (int(enemy.x), int(enemy.y)))
    assert game.dispatcher.order_log[-1].order_type is main_module.OrderType.RECOVER
    for _ in range(200):
        main_module.run_frame(game, 1 / 60)
        if enemy.id not in game.service.mechs:
            break
    _shot(game, "h4_recover_done")
    assert enemy.id not in game.service.mechs, "残骸未回收离场"
    assert any(k == "object_recovered" for k, _e in events)
    assert game.requisition_points == 500 + round(float(enemy.hull_ratio) * SALVAGE_BASE_RP)


def test_refit_journey(game: main_module.Game) -> None:
    """维修旅程：受损友军 → 右键维修站 → GETFIXED 指令 → 驻留恒速恢复 → hull 修满
    收口（REPAIR_HULL_PER_S × 驻留时长）。"""
    _hold_enemy_fire(game)
    uid = next(uid for uid, m in game.service.mechs.items() if m.faction.value == "player")
    game.service.selected_ids = [uid]
    player = game.service.mechs[uid]
    player.chassis.apply_damage(MechLocation.CT, 10.0)
    hull_damaged = player.hull
    assert hull_damaged < player.max_hull
    bay = BattleObject(index=91, x=player.x + 64.0, y=player.y, refit=True)
    game.service.add_object(bay)
    _right_click(game, (int(bay.x), int(bay.y)))
    assert game.dispatcher.order_log[-1].order_type is main_module.OrderType.GETFIXED
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h4_refit_dwell")
    for _ in range(300):  # 10 伤 / 6 hp·s ≈ 1.7s + 在途 0.7s（余量收口）
        main_module.run_frame(game, 1 / 60)
        if uid not in game.service._refit_pending:  # 服务层修满收口（滞后 hull 一帧）
            break
    assert player.hull == pytest.approx(player.max_hull), "驻留维修未修满"
    assert uid not in game.service._refit_pending, "修满未收口"
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h4_refit_done")


def test_uat_screenshot_sizes(game: main_module.Game) -> None:
    """截图子门禁尺寸校验（三张全量目检人工复核）。"""
    for name in ("h4_recover_done", "h4_refit_dwell", "h4_refit_done"):
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
