"""波R10 钉测（用户五问考证落地）：
① 战报颜色分级（击毁橙/阵亡红/重创黄/回收绿/对象灰——「不明显」反馈）；
② 3D HUD 补战术 minimap（2D TACMAP 同链——true3d 无缩略图反馈）；
③ 官方速度直源（MaxRunSpeed 23 m/s × tile 10m → 跑 73.6 px/s；旧 96 超上限）；
④ 出击部署缓冲 3s（简报确认后冻结期可摆位——「点击出击就已开始战斗」反馈）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import MOVE_SPEED_PX_S
from pymc2.domain.entities.vehicle import VEHICLE_MOVE_SPEED_PX_S
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.services.battle_service import create_m2_battle


@pytest.fixture()
def game_true3d() -> main_module.Game:
    pygame.init()
    screen = pygame.display.set_mode(main_module.SCREEN_SIZE if hasattr(main_module, "SCREEN_SIZE") else (1280, 720))
    built = main_module.create_game(screen, projection="true3d")
    main_module.run_frame(built, 1 / 60)
    return built


class TestBattleLogColors:
    """R10-① 战报分级配色：事件类型一色一位（击毁橙/阵亡红/重创黄/回收绿）。"""

    def test_enemy_kill_orange_own_death_red(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log.clear()
        game.service.combat_hook("destroy", {"target_id": "ex-01", "x": 0.0, "y": 0.0})
        game.service.combat_hook("destroy", {"target_id": "px-01", "x": 0.0, "y": 0.0})
        assert list(game.battle_log) == [
            ("击毁 ex-01", main_module.BATTLE_LOG_COLOR_KILL),
            ("击毁 px-01", main_module.BATTLE_LOG_COLOR_DEATH),  # 己方机毁 → 红色警示
        ]

    def test_object_destroyed_gray(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log.clear()
        game.service.combat_hook("object_destroyed", {})
        assert list(game.battle_log) == [("摧毁场景对象", main_module.BATTLE_LOG_COLOR_OBJECT)]


class TestOfficialSpeed:
    """R10-③ 官方速度直源：MaxRunSpeed 23 m/s × tile 10m = 跑 73.6 px/s。"""

    def test_mech_walk_49_run_73(self) -> None:
        assert MOVE_SPEED_PX_S == 49.0  # 走 49 px/s（≈15 m/s）× RUN_SPEED_FACTOR 1.5 ≈ 73.6
        run_px_s = main_module.RUN_SPEED_FACTOR * MOVE_SPEED_PX_S
        assert run_px_s == pytest.approx(73.5, abs=0.1)  # = 官方 MaxRunSpeed 23 m/s

    def test_vehicle_66_run_99(self) -> None:
        assert VEHICLE_MOVE_SPEED_PX_S == 66.0  # 侦察载具档（31 m/s = 99 px/s）

    def test_movement_distance_per_second(self) -> None:
        battle = create_m2_battle()
        mech = battle.mechs["px-01"]
        start_y = mech.y
        battle.move_mech("px-01", mech.x, mech.y - 200.0)  # 北向（避开 px-02 占位让路）
        battle.tick(1.0)  # 1 秒 = 49px（旧 96 → 减半，用户反馈「速度偏快」）
        assert start_y - mech.y == pytest.approx(MOVE_SPEED_PX_S, abs=0.5)


class TestTrue3dMinimap:
    """R10-② 3D HUD 补缩略图：程序化高程底图 + draw_minimap_overlay 同链复用。"""

    def test_minimap_base_baked_from_elevation(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        assert renderer._minimap_base is not None  # 首帧渲染已烘焙（按 service 缓存）
        size = renderer._minimap_base.get_size()
        assert size[0] == size[1]  # 方形缩略图

    def test_minimap_draw_smoke(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        overlay = pygame.Surface(renderer.size, pygame.SRCALPHA)
        renderer._draw_minimap(game.service, game.camera.x, game.camera.y, overlay)  # 不崩


class TestDeployFreeze:
    """R10-④ 出击部署缓冲：简报确认 → 3s 冻结（可摆位）→ 自动开战。"""

    def test_confirm_enters_battle_with_freeze(self) -> None:
        pygame.init()
        try:
            screen = pygame.display.set_mode((1280, 720))
            game = main_module.create_game(screen, projection="true3d")
            main_module.run_frame(game, 1 / 60)
            mission = type("M", (), {"mission_id": "m1", "title": "测试任务"})()
            main_module._open_briefing(game, mission, None, None)
            for _ in range(30):
                main_module.run_frame(game, 1 / 60)  # R5 冷却
            main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
            assert game.screen_state == "battle"
            assert game.deploy_timer_s == main_module.DEPLOY_FREEZE_S  # 部署期启动
            # 部署期下令摆位：指令受理、tick 冻结（机甲不动）
            mech = game.service.mechs["px-01"]
            start = (mech.x, mech.y)
            game.service.move_mech("px-01", mech.x + 100.0, mech.y)
            for _ in range(60):
                main_module.run_frame(game, 1 / 60)  # 1s < 3s 冻结
            assert mech.x == start[0] and mech.y == start[1]  # 冻结：零位移
            assert game.deploy_timer_s is not None
            # 冻结耗尽 → 自动开战
            for _ in range(180):
                main_module.run_frame(game, 1 / 60)
            assert game.deploy_timer_s is None
            assert mech.x > start[0]  # 开战：摆位指令生效
        finally:
            pygame.quit()
