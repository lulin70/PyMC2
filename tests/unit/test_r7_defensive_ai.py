"""波R7 敌方防御待机 AI 回归钉测（用户裁决：Q3 难度根因要修——官方源码管理
方式实证：mc2_01.abl 触发器分波 + Warriors/*.abl 每组 FSM 接触半径 125-300px
setTargetPriority 直源；PyMC2 最小语义 = 待机（不追击）+ 接触激活 latch）。"""

from __future__ import annotations

from pathlib import Path

import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction
from pymc2.services.ai_commander import CONTACT_RADIUS_PX, AiCommander
from pymc2.services.battle_service import create_m2_battle


@pytest.fixture()
def battle() -> object:
    return create_m2_battle()


class TestDefensiveIdle:
    """defensive=True：未接触待机（不下发任何指令）；接触激活 latch。"""

    def test_far_enemies_stay_idle(self, battle: object) -> None:
        """玩家全量撤出接触半径（max(300px, 敌武器射程)）→ propose 零指令。

        注：create_m2_battle 初始阵位 px-02 与敌 320px < 敌武器射程 360px
        （官方火力自由语义正确激活），故先拉远再断言待机。
        """
        commander = AiCommander(Faction.ENEMY, defensive=True)
        for player in (battle.mechs["px-01"], battle.mechs["px-02"]):
            player.x, player.y = 10.0, 10.0  # 地图左上角，远离全部敌方出生点
        orders = commander.propose(battle)
        assert orders == []

    def test_contact_activates_and_latches(self, battle: object) -> None:
        """玩家进入接触半径 → 该敌激活出指令；玩家再拉远仍保持激活（latch）。"""
        commander = AiCommander(Faction.ENEMY, defensive=True)
        enemy = next(m for m in battle.mechs.values() if m.faction is Faction.ENEMY)
        player = battle.mechs["px-01"]
        enemy.x, enemy.y = player.x + 350.0, player.y  # < max(300, 360)=360
        orders = commander.propose(battle)
        assert len(orders) == 1  # 仅接触单位激活
        assert orders[0].unit_ids == (enemy.id,)
        enemy.x, enemy.y = player.x + 1000.0, player.y  # 拉远
        orders = commander.propose(battle)
        assert len(orders) == 1  # latch：激活不回退

    def test_weapon_range_extends_contact_radius(self, battle: object) -> None:
        """接触半径 = max(300px, 武器射程)——射程 360 的单位 350px 即激活。"""
        commander = AiCommander(Faction.ENEMY, defensive=True)
        enemy = next(m for m in battle.mechs.values() if m.faction is Faction.ENEMY)
        player = battle.mechs["px-01"]
        assert enemy.weapon.range_px > CONTACT_RADIUS_PX  # 前提：射程主导
        enemy.x, enemy.y = player.x + 350.0, player.y
        assert commander._is_activated(enemy, battle)

    def test_within_300_no_weapon_dominance(self, battle: object) -> None:
        """距离 < 300px 恒激活（官方接触区间下限以上兜底）。"""
        commander = AiCommander(Faction.ENEMY, defensive=True)
        enemy = next(m for m in battle.mechs.values() if m.faction is Faction.ENEMY)
        player = battle.mechs["px-01"]
        enemy.x, enemy.y = player.x + 280.0, player.y
        assert commander._is_activated(enemy, battle)


class TestPlayerSideUnchanged:
    """玩家侧指挥官（Q 托管）defensive=False 存量口径：远距也出指令。"""

    def test_player_commander_active_by_default(self, battle: object) -> None:
        commander = AiCommander(Faction.PLAYER)
        orders = commander.propose(battle)
        assert len(orders) > 0  # 远距仍追击（demo/托管回归红线）

    def test_default_constructor_defensive_off(self) -> None:
        assert AiCommander(Faction.ENEMY).defensive is False  # 存量构造不变


class TestMainWiring:
    """交互/任务会话敌方指挥官注入 defensive=True（main() 交互循环接线，
    create_game 不挂 commander → 源码 pin 两处构造点）。"""

    def test_enemy_commander_defensive_pinned_in_source(self) -> None:
        source = Path(main_module.__file__).read_text(encoding="utf-8")
        wiring = source.count("AiCommander(Faction.ENEMY, defensive=True)")
        assert wiring == 2  # 交互模式 + 任务会话两条接线均注入防御待机语义
