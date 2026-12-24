"""波R9 结算防误触 + 战报追踪钉测（用户反馈：①战败/战胜不清楚，战斗详情供
debug 可关；②战斗结束应进结算再看下一关——战斗连点余波「即开即关」结算屏
= APP 突然结束 BUG 根因，R9 打开首 24 帧确认零消费 + 终局回主菜单重开）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


@pytest.fixture()
def game_true3d() -> main_module.Game:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    built = main_module.create_game(screen, projection="true3d")
    main_module.run_frame(built, 1 / 60)
    return built


class TestBattleLog:
    """R9 战报追踪：combat_hook 事件入环形队列（V 键开关，缺省开——debug 可关）。"""

    def test_destroy_event_logged(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log.clear()
        game.service.combat_hook("destroy", {"target_id": "ex-01", "x": 0.0, "y": 0.0})
        assert list(game.battle_log) == [("击毁 ex-01", main_module.BATTLE_LOG_COLOR_KILL)]

    def test_recover_event_logged_with_rp(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log.clear()
        game.requisition_points = 0
        game.service.combat_hook("object_recovered", {"hull_ratio": 0.5, "unit_id": "ex-01"})
        assert list(game.battle_log) == [("回收残骸 +22 RP", main_module.BATTLE_LOG_COLOR_RECOVER)]

    def test_crippled_and_death_logged(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log.clear()
        game.service.combat_hook("radio", {"event": "mechcrippled", "unit_id": "px-02", "pilot": 2})
        game.service.combat_hook("radio", {"event": "deathscream", "unit_id": "px-02", "pilot": 2})
        assert list(game.battle_log) == [
            ("警告：px-02 完好率不足 40%", main_module.BATTLE_LOG_COLOR_CRIPPLED),
            ("px-02 阵亡", main_module.BATTLE_LOG_COLOR_DEATH),
        ]

    def test_ring_buffer_capped_at_six(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log.clear()
        for index in range(8):
            game.service.combat_hook("destroy", {"target_id": f"ex-{index:02d}", "x": 0.0, "y": 0.0})
        assert len(game.battle_log) == 6  # maxlen 环形（旧事件滚出）

    def test_v_key_toggles_visibility(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        assert game.battle_log_visible is True  # 缺省开
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.BATTLE_LOG_KEY))
        assert game.battle_log_visible is False
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.BATTLE_LOG_KEY))
        assert game.battle_log_visible is True

    def test_draw_smoke(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log.clear()
        game.service.combat_hook("destroy", {"target_id": "ex-01", "x": 0.0, "y": 0.0})
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        renderer.render(game.service, game.camera.x, game.camera.y)
        main_module._draw_battle_log(game)  # 半透明底条 + CJK 文本渲染不崩

    def test_hidden_draw_noop(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        game.battle_log_visible = False
        game.service.combat_hook("destroy", {"target_id": "ex-01", "x": 0.0, "y": 0.0})
        main_module._draw_battle_log(game)  # 关闭态零绘制（no-op smoke）


class TestSettlementWiringSourcePin:
    """终局回主菜单（R9-③）：_campaign_session 抽取 + 外层 while 接线源码 pin。"""

    def test_campaign_session_r9_wiring_pinned(self) -> None:
        source = main_module.Path(main_module.__file__).read_text(encoding="utf-8")
        assert "def _campaign_session(state: CampaignState) -> bool:" in source
        assert "return True  # R9：回主菜单可重开战役" in source
        assert source.count("return True  # R9：回主菜单可重开战役") == 2  # 终局 + 重试耗尽
        assert "if not _campaign_session(state) or args.demo:" in source
