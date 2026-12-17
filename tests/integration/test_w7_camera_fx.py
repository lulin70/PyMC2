"""W7 镜头/特效/音频集成测试（W7_TEST_PLAN §3：I1-I8，8 例）。

真实 create_game 战局（dummy 驱动）：三档拾取 ≤1 tile（I1）、条带缓存档位失效
（I2）、top 默认逐字节钉（I3，D8 口径）、combat_hook 三事件（I4）、FX 注入绘制
（I5）、40 单位帧预算（I6，FR-4.3）、存读档相机/缩放保持（I7）、HUD 提示（I8）。
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, FireMode, Mech, Weapon
from pymc2.presentation.particles import PARTICLE_LIMIT
from pymc2.presentation.projection import ALTITUDE_DEFAULT_PX, ALTITUDE_SCREEN_PX, ALTITUDE_ZOOMIN_PX
from pymc2.presentation.renderer import _HINT_TEXT, Renderer
from pymc2.services.battle_service import BattleService, create_m2_battle
from pymc2.services.campaign_state import start_campaign
from pymc2.services.save_service import SaveService

SCREEN_SIZE = (1280, 720)


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def _wheel(button: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=(320, 240))


def _quiet_battle() -> BattleService:
    """全员 HOLD 的 M2 战局（I3 字节钉：零交战 → 零粒子/音频事件）。"""
    service = create_m2_battle(rng=random.Random(1))
    for unit_id in service.mechs:
        service.set_fire_mode(unit_id, FireMode.HOLD)
    return service


class TestCameraZoomIntegration:
    def test_i1_iso_three_altitude_pick_roundtrip(self, screen: pygame.Surface) -> None:
        """I1：三档各取 5 屏点逆变换回世界再投影——往返偏差 ≤1 tile（FR-1.5）。"""
        game = main_module.create_game(screen, service=_quiet_battle(), projection="isometric")
        for altitude in (ALTITUDE_ZOOMIN_PX, ALTITUDE_DEFAULT_PX, ALTITUDE_SCREEN_PX):
            game.renderer.set_altitude(altitude)
            for sx, sy in ((300, 200), (640, 360), (900, 500), (500, 300), (760, 420)):
                wx, wy = game.renderer.screen_to_world(float(sx), float(sy), 0.0, 0.0)
                rx, ry = game.renderer.world_to_screen(wx, wy, 0.0, 0.0)
                assert abs(rx - sx) <= TILE_SIZE_PX, (altitude, sx, sy, rx)
                assert abs(ry - sy) <= TILE_SIZE_PX, (altitude, sx, sy, ry)

    def test_i2_strip_cache_altitude_invalidation(self, screen: pygame.Surface) -> None:
        """I2：切档后 _strip_cache 清空重建；同档量化带内平移不重建（量化键正确）。"""
        game = main_module.create_game(screen, service=_quiet_battle(), projection="isometric")
        renderer = game.renderer
        renderer.render(game.service, 0.0, 0.0)
        assert len(renderer._strip_cache) > 0
        renderer.set_altitude(ALTITUDE_ZOOMIN_PX)
        assert len(renderer._strip_cache) == 0  # 切档即失效（D3）
        renderer.render(game.service, 0.0, 0.0)
        assert len(renderer._strip_cache) > 0
        key = next(iter(renderer._strip_cache))
        reused = renderer._strip_cache[key]
        renderer.render(game.service, 8.0, 0.0)  # 纯横向平移：cam_cy/scale 不变 → 同档量化带
        assert renderer._strip_cache.get(key) is reused  # 同档平移复用缓存
        renderer.render(game.service, 0.0, 48.0)  # cam_cy 360→408：跨量化档
        assert renderer._strip_cam_quant == (12, round(ALTITUDE_ZOOMIN_PX))


class TestRegressionPins:
    def test_i3_top_default_render_byte_pin(self, screen: pygame.Surface) -> None:
        """I3：默认构造 top 两帧渲染 vs 无 FX 基线 renderer——diff = 0（D8 回归钉）。"""
        service = _quiet_battle()
        game = main_module.create_game(screen, service=service)  # top 缺省 + FX 注入 + hook 挂载
        baseline = Renderer(screen, elevation=service.elevation)  # W6 前现状等价构造
        for _ in range(2):
            main_module.run_frame(game, 1 / 60)  # dummy 鼠标 (0,0) → 钳制零位移
            game_frame = pygame.image.tobytes(screen, "RGB")
            baseline.render(game.service, game.camera.x, game.camera.y)
            assert pygame.image.tobytes(screen, "RGB") == game_frame

    def test_i4_combat_hook_three_events_in_battle(self) -> None:
        """I4：真实战局推进至开火/命中/击毁 → hook 收到对应 kind 序列；hook 不扰动帧输出。"""

        def build() -> BattleService:
            service = BattleService(rng=random.Random(7))
            service.add_mech(Mech("a", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("gauss", 200, 500.0, 0.1)))
            service.add_mech(Mech("b", Faction.ENEMY, 300.0, 100.0, hull=30, weapon=Weapon("ml", 5, 400.0, 9.9)))
            return service

        events: list[tuple[str, dict]] = []
        hooked = build()
        hooked.combat_hook = lambda kind, payload: events.append((kind, payload))
        assert hooked.fire_at("a", "b")
        for _ in range(60):
            hooked.tick(1 / 60)
        # G1 deathscream 走 radio 通道（combat_hook 同帧双分发）
        assert [kind for kind, _payload in events if kind != "radio"] == ["fire", "impact", "destroy"]
        assert events[0][1]["attacker_id"] == "a"
        assert events[1][1]["will_hit"] is True
        assert events[2][1]["target_id"] == "b"

        # 同脚本重跑（同 seed、全新 service）：hook 挂载与 hook=None 帧输出逐帧一致（零扰动）。
        def script(service: BattleService) -> list[tuple[float, float, float, float, float, float]]:
            assert service.fire_at("a", "b")
            frames = []
            for _ in range(60):
                service.tick(1 / 60)
                a, b = service.get("a"), service.get("b")
                assert a is not None and b is not None
                frames.append((a.x, a.y, a.hull, b.x, b.y, b.hull))
            return frames

        plain = script(build())
        plain_hooked = build()
        plain_hooked.combat_hook = lambda kind, payload: events.append((kind, payload))
        assert script(plain_hooked) == plain  # hook 只读事件，不触碰战局状态


class TestFxIntegration:
    def test_i5_fx_layer_draws_and_decays(self, screen: pygame.Surface) -> None:
        """I5：set_particle_layer 后爆炸事件帧 → 屏幕出现非底色粒子像素；帧后池衰减。"""
        game = main_module.create_game(screen, service=_quiet_battle(), projection="isometric")
        game.renderer.render(game.service, 0.0, 0.0)
        before = game.screen.get_at((640, 360))[:3]
        game.fx.on_event("impact", {"will_hit": True, "impact_x": 640.0, "impact_y": 360.0})
        game.renderer.render(game.service, 0.0, 0.0)  # 不 tick：粒子静止于爆点
        after = game.screen.get_at((640, 360))[:3]
        assert after != before  # 爆炸粒子像素出现（FR-2.2）
        game.fx.update(game.service, 1.0)  # 爆炸寿命 0.6s < 1.0s → 池衰减至空
        assert game.fx.pool.count == 0

    def test_i6_frame_budget_40_units_full_fx(self, screen: pygame.Surface) -> None:
        """I6：40 单位交战 + FX 满载 P95 ≤33ms（FR-4.3 硬门）；FX 存在本身对存量
        基线劣化 ≤20%（默认战局空池路径对照，FR-4.3 第二分句——512 粒满载为
        额外内容增量，其上限由 P95 硬门约束）。"""

        def battle40() -> BattleService:
            service = BattleService(rng=random.Random(7))
            for index in range(20):
                service.add_mech(
                    Mech(
                        f"pp-{index:02d}",
                        Faction.PLAYER,
                        150.0 + (index % 5) * 24.0,
                        120.0 + (index // 5) * 96.0,
                        hull=120,
                        weapon=Weapon("gun", 4, 600.0, 0.12),
                    )
                )
                service.add_mech(
                    Mech(
                        f"ee-{index:02d}",
                        Faction.ENEMY,
                        550.0 + (index % 5) * 24.0,
                        120.0 + (index // 5) * 96.0,
                        hull=120,
                        weapon=Weapon("gun", 4, 600.0, 0.12),
                    )
                )
            return service

        def measure(game: main_module.Game, *, fx_full: bool, frames: int) -> tuple[float, float]:
            pool = game.fx.pool
            samples: list[float] = []
            for round_index in range(frames + 5):  # 前 5 帧预热（一次性烘焙不入样）
                if fx_full:
                    for i in range(PARTICLE_LIMIT):
                        pool.spawn("explosion", 200.0 + (i % 40) * 22.0, 100.0 + (i // 40) * 40.0, 12.0, 8.0, 9.9, 5.0)
                if round_index < 5:
                    main_module.run_frame(game, 1 / 60)
                    continue
                start = time.perf_counter()
                main_module.run_frame(game, 1 / 60)
                samples.append((time.perf_counter() - start) * 1000.0)
            samples.sort()
            return sum(samples) / len(samples), samples[int(0.95 * len(samples))]

        fx_game = main_module.create_game(screen, service=battle40(), projection="isometric")
        _fx_avg, fx_p95 = measure(fx_game, fx_full=True, frames=150)
        assert fx_p95 <= 33.0, f"P95={fx_p95:.2f}ms"

        quiet = _quiet_battle()  # HOLD 全员：池空 → FX 系统存在但零发射/零 blit
        loaded = main_module.create_game(screen, service=quiet)
        bare = main_module.create_game(screen, service=_quiet_battle())
        bare.renderer.set_particle_layer(None)
        bare.service.combat_hook = None
        loaded_avg, _ = measure(loaded, fx_full=False, frames=100)
        bare_avg, _ = measure(bare, fx_full=False, frames=100)
        assert loaded_avg <= bare_avg * 1.2, f"avg loaded={loaded_avg:.3f}ms bare={bare_avg:.3f}ms（>20%）"


class TestPersistenceAndHud:
    def test_i7_quick_save_load_keeps_camera_and_zoom(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """I7：快存→快读后 camera/zoom 状态保持，战局恢复且 combat_hook 重挂（E5 前置）。"""
        pygame.init()
        try:
            small = pygame.display.set_mode((640, 480))  # 取相机滚动余量（max_x=640）
            game = main_module.create_game(
                small, service=create_m2_battle(rng=random.Random(3)), projection="isometric"
            )
            game.campaign = start_campaign()
            monkeypatch.setattr(main_module, "_SAVE_SERVICE", SaveService(root=tmp_path))
            victim = game.service.get("px-01")
            assert victim is not None
            victim.take_damage(30.0)
            game.service.selected_ids = ["px-01"]
            game.camera.x, game.camera.y = 100.0, 200.0
            game.camera_ctl.handle_event(game, _wheel(4))
            game.camera_ctl.handle_event(game, _wheel(4))
            assert game.camera.zoom_index == 0 and game.renderer.altitude == ALTITUDE_ZOOMIN_PX
            main_module._quicksave(game)
            main_module._quickload(game)  # 相机/缩放不在存档内（W4 口径）：读档不得扰动
            assert (game.camera.x, game.camera.y) == (100.0, 200.0)  # 相机保持（dt=0 仅钳制）
            assert game.camera.zoom_index == 0  # 缩放档保持
            assert game.renderer.altitude == ALTITUDE_ZOOMIN_PX
            assert game.service.combat_hook is not None  # 读档重建 service 后 hook 重挂
            restored = game.service.get("px-01")
            assert restored is not None and restored.hull_ratio == pytest.approx(0.7)
        finally:
            pygame.quit()

    def test_i8_hud_hint_mentions_mute_and_wheel(self, screen: pygame.Surface) -> None:
        """I8：show_hints 文案含「M」与滚轮提示（D9，面板/回退 HUD 共用 _HINT_TEXT）。"""
        game = main_module.create_game(screen, service=_quiet_battle())  # top 缺省回退 HUD 路径
        game.renderer.render(game.service, 0.0, 0.0, show_hints=True)  # 渲染不抛
        assert "M: SOUND" in _HINT_TEXT
        assert "ZOOM" in _HINT_TEXT
