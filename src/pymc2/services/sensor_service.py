"""传感器雷达服务（W9 2.28，M6 感知组）：玩家方雷达网三态探测。

MC2 参照：传感器范围（sensor range）信息分层——可视/雷达/未知。
口径（W9_DESIGN §1 M6 / 需求 FR-B4）：
- 三态：可视 = 雷达圈内且 LOS 通；雷达 = 圈内但 LOS 被挡；未知 = 圈外；
- 默认半径 5 tile（S2 对齐原版折算）；玩家方全部存活单位共享一张雷达网
  （任一单位满足即判）；
- 纯感知层（本波口径）：输出只供 HUD 呈现（minimap 敌点过滤/变色 + 范围圈），
  AI/命中判定不消费（零玩法耦合——detect 不写战斗状态）。
"""

from __future__ import annotations

import math
from enum import Enum
from typing import TYPE_CHECKING

from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction

if TYPE_CHECKING:
    from pymc2.services.battle_service import BattleService

# 2.28 DOD：默认雷达半径 5 tile（折算口径，S2 对齐原版）。
DEFAULT_SENSOR_RADIUS_TILES = 5.0


class SensorState(Enum):
    """探测三态（MC2 信息分层）：VISIBLE 可视 / RADAR 雷达 / UNKNOWN 未知。"""

    VISIBLE = "visible"
    RADAR = "radar"
    UNKNOWN = "unknown"


def detect(battle: BattleService, radius_tiles: float = DEFAULT_SENSOR_RADIUS_TILES) -> dict[str, SensorState]:
    """玩家方雷达网三态分类：存活敌方单位 id → SensorState（纯函数，零状态副作用）。

    判定（任一存活玩家单位满足即可）：圈内（tile 距 ≤ radius_tiles）且 LOS 通
    → VISIBLE；圈内 LOS 被挡 → RADAR；圈外 → UNKNOWN。LOS 经
    ElevationGrid.has_line_of_sight（flat 快路径恒通——存量 flat 战局圈内即可视）。
    阵亡敌方单位不入表（残骸沿用 minimap 灰点存量口径）。"""
    players = [unit for unit in battle.mechs.values() if unit.faction is Faction.PLAYER and unit.alive]
    states: dict[str, SensorState] = {}
    for enemy in battle.mechs.values():
        if enemy.faction is not Faction.ENEMY or not enemy.alive:
            continue
        state = SensorState.UNKNOWN
        for player in players:
            dist_tiles = math.hypot(enemy.x - player.x, enemy.y - player.y) / TILE_SIZE_PX
            if dist_tiles > radius_tiles:
                continue
            if battle.elevation.has_line_of_sight(player.tile, enemy.tile):
                state = SensorState.VISIBLE
                break
            state = SensorState.RADAR
        states[enemy.id] = state
    return states
