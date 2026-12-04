"""W9 M6 感知单测（W9_TEST_PLAN §2.5：U31-U33，3 例）。

2.28 传感器雷达三态（可视/雷达/未知）+ 默认半径 5 tile + HUD 敌点过滤/变色 +
纯感知层隔离（detect 输出不进 AI/命中判定）。U34（UV 预算）属批 C——批 A 已交付
UV 重心双路径，I6 满载（默认 barycentric 路径）覆盖帧预算口径。
"""

from __future__ import annotations

import pygame

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import MAP_TILES, TILE_SIZE_PX, Faction, Mech, Weapon
from pymc2.domain.orders.tactical_order import OrderType
from pymc2.presentation import tactical_hud as th
from pymc2.services.battle_service import BattleService
from pymc2.services.order_dispatcher import OrderDispatcher
from pymc2.services.sensor_service import DEFAULT_SENSOR_RADIUS_TILES, SensorState, detect


def _tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2)


def _battle(enemy_tiles: tuple[tuple[int, int], ...], elevation: ElevationGrid | None = None) -> BattleService:
    """标准探测战局：单玩家单位 (10,10) + 指定 tile 敌方编队。"""
    service = BattleService(elevation=elevation)
    service.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center((10, 10)), weapon=Weapon("ppc", 25, 420.0, 2.0)))
    for index, tile in enumerate(enemy_tiles):
        service.add_mech(
            Mech(f"ex-{index + 1:02d}", Faction.ENEMY, *_tile_center(tile), weapon=Weapon("mlaser", 15, 360.0, 2.5))
        )
    return service


class TestSensorStates:
    def test_u31_three_state_classification(self) -> None:
        """U31：三态判定——可视（LOS）/雷达（范围内非 LOS）/未知（圈外）。"""
        # 可视：圈内（3 tile）LOS 通（flat 快路径恒通）
        service = _battle(((13, 10),))
        assert detect(service) == {"ex-01": SensorState.VISIBLE}
        # 未知：圈外（12 tile > 5）
        assert detect(_battle(((22, 10),))) == {"ex-01": SensorState.UNKNOWN}
        # 雷达：圈内但 LOS 被挡（中途 3 级高墙 → 插值视线 1.0 被遮）
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        for tile_x in (11, 12):
            rows[10][tile_x] = 3
        walled = _battle(((13, 10),), elevation=ElevationGrid(rows))
        assert detect(walled) == {"ex-01": SensorState.RADAR}
        # 阵亡敌不入三态表（残骸灰点沿用存量口径）
        enemy = service.get("ex-01")
        assert enemy is not None
        enemy.take_damage(10_000)
        assert detect(service) == {}

    def test_u32_default_radius_and_hud_filter_colors(self) -> None:
        """U32：默认 5 tile 半径折算（圈缘可视/圈外未知）；HUD 敌点过滤/变色同步。"""
        assert DEFAULT_SENSOR_RADIUS_TILES == 5.0
        # 半径折算：圈缘 5 tile → 可视；6 tile → 未知
        assert detect(_battle(((15, 10),))) == {"ex-01": SensorState.VISIBLE}
        assert detect(_battle(((16, 10),))) == {"ex-01": SensorState.UNKNOWN}
        # 半径参数生效：收紧 2 → 3 tile 敌即圈外未知
        assert detect(_battle(((13, 10),)), radius_tiles=2.0) == {"ex-01": SensorState.UNKNOWN}
        # HUD 同步：UNKNOWN 不画 / RADAR 琥珀 / VISIBLE 红 / 缺省（None）存量红
        service = _battle(((13, 10),))
        enemy = service.get("ex-01")
        assert enemy is not None
        base = th.bake_minimap(pygame.Surface((1280, 640)))
        dot = th.world_to_minimap(enemy.x, enemy.y)  # 敌点缩略图坐标
        for states, expected in (
            ({"ex-01": SensorState.VISIBLE}, th._MINIMAP_ENEMY),
            ({"ex-01": SensorState.RADAR}, th._MINIMAP_RADAR),
        ):
            screen = pygame.Surface((208, 208))
            th.draw_minimap_overlay(
                screen,
                origin=(0, 0),
                base=base,
                viewport_corners_world=[],
                units=list(service.mechs.values()),
                target=None,
                sensor_states=states,
                sensor_radius_tiles=DEFAULT_SENSOR_RADIUS_TILES,
            )
            assert screen.get_at(dot)[:3] == expected
        # 圈外未知：敌点不显示（像素保持底图色，非任何敌点色）
        screen_unknown = pygame.Surface((208, 208))
        th.draw_minimap_overlay(
            screen_unknown,
            origin=(0, 0),
            base=base,
            viewport_corners_world=[],
            units=list(service.mechs.values()),
            target=None,
            sensor_states={"ex-01": SensorState.UNKNOWN},
            sensor_radius_tiles=DEFAULT_SENSOR_RADIUS_TILES,
        )
        unknown_pixel = screen_unknown.get_at(dot)[:3]
        assert unknown_pixel != th._MINIMAP_ENEMY and unknown_pixel != th._MINIMAP_RADAR
        # 缺省（None）= 存量口径：敌点恒红（零改动回归钉）
        screen_plain = pygame.Surface((208, 208))
        th.draw_minimap_overlay(
            screen_plain,
            origin=(0, 0),
            base=base,
            viewport_corners_world=[],
            units=list(service.mechs.values()),
            target=None,
        )
        assert screen_plain.get_at(dot)[:3] == th._MINIMAP_ENEMY

    def test_u33_sensing_isolated_from_ai_and_hit_judgment(self) -> None:
        """U33：detect 输出不进 AI/命中判定（纯感知层口径，零玩法耦合）。"""
        # 命中判定不消费感知：圈外（UNKNOWN）敌在武器射程内仍正常击发
        shooter = _battle(((22, 10),))  # 12 tile = 384px：传感器圈外、武器射程内（420px）
        assert detect(shooter) == {"ex-01": SensorState.UNKNOWN}
        assert shooter.fire_at("px-01", "ex-01") is True
        assert len(shooter.projectiles) == 1
        # AI 自动交战不消费感知：圈外敌仍被锁定并下发 ATTACK_OBJECT
        auto = _battle(((22, 10),))
        auto.dispatcher = OrderDispatcher()
        auto.tick(1 / 60)
        assert any(
            order.order_type is OrderType.ATTACK_OBJECT and order.target_unit_id == "ex-01"
            for order in auto.dispatcher.order_log
        )
