"""W7 粒子系统单测（W7_TEST_PLAN §2.3：U12-U16，6 例）。

设计（docs/W7_DESIGN_20261203.md D6）：定容池（512 上限、寿命消散、swap-remove）
+ 四发射器（拖尾/爆炸+miss 尘土/烟雾/火焰）+ 渲染默认零耦合（D8 字节钉前提）。
"""

from __future__ import annotations

from collections.abc import Iterator

import pygame
import pytest

from pymc2.domain.systems.ballistic import Projectile, WeaponType
from pymc2.presentation.particles import (
    EXPLOSION_COUNT,
    MISS_DUST_COUNT,
    PARTICLE_LIMIT,
    FXDirector,
    ParticlePool,
)
from pymc2.services.battle_service import create_m2_battle


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode((640, 480))
    finally:
        pygame.quit()


class TestParticlePool:
    def test_u12_pool_limit(self) -> None:
        """U12：一次性 spawn >512 → 池内 ≤512，不抛异常（FR-2.5 上限口径）。"""
        pool = ParticlePool()
        for index in range(PARTICLE_LIMIT + 100):
            assert pool.spawn("trail", float(index), 0.0, 0.0, 0.0, 1.0, 2.0) == (index < PARTICLE_LIMIT)
        assert pool.count == PARTICLE_LIMIT

    def test_u13_life_decay_and_burnout(self) -> None:
        """U13：update(dt) 后 life 递减；爆炸 24 粒 0.6s 内消散（池空）。"""
        fx = FXDirector()
        service = create_m2_battle()
        fx.on_event("impact", {"will_hit": True, "impact_x": 100.0, "impact_y": 100.0})
        assert fx.pool.count == EXPLOSION_COUNT
        fx.update(service, 0.3)
        assert fx.pool.count == EXPLOSION_COUNT  # 寿命未到不移除
        assert all(fx.pool.life[i] < fx.pool.max_life[i] for i in range(fx.pool.count))
        fx.update(service, 0.35)  # 累计 0.65s > 0.6s → 全部移除
        assert fx.pool.count == 0


class TestEmitters:
    def test_u14_projectile_emitters(self) -> None:
        """U14（事件侧）：拖尾/爆炸/miss 尘土计数——24 粒爆炸、8 粒尘土。"""
        service = create_m2_battle()
        service.projectiles.append(
            Projectile("px-01", "ex-01", 200.0, 336.0, 592.0, 336.0, 10, True, wtype=WeaponType.BALLISTIC)
        )
        fx = FXDirector()
        fx.update(service, 1 / 60)
        assert fx.pool.count_kind("trail") == 1  # 每飞行弹丸每帧 1 粒（D6）

        hit_fx = FXDirector()
        hit_fx.on_event("impact", {"will_hit": True, "impact_x": 592.0, "impact_y": 336.0})
        assert hit_fx.pool.count_kind("explosion") == EXPLOSION_COUNT

        miss_fx = FXDirector()
        miss_fx.on_event("impact", {"will_hit": False, "impact_x": 600.0, "impact_y": 340.0})
        assert miss_fx.pool.count_kind("dust") == MISS_DUST_COUNT

    def test_u14_self_emitters(self) -> None:
        """U14（自持侧）：hull_ratio ≤0.5 存活机甲冒烟；destroy 位置起火。"""
        service = create_m2_battle()
        damaged = service.get("px-01")
        assert damaged is not None
        damaged.take_damage(60.0)  # hull_ratio 0.4 ≤ 0.5
        fx = FXDirector()
        fx.update(service, 0.2)  # ≥ 0.15s 发射间隔 → 1 粒
        assert fx.pool.count_kind("smoke") == 1

        fire_fx = FXDirector()
        fire_fx.on_event("destroy", {"target_id": "ex-01", "x": 592.0, "y": 336.0})
        fire_fx.update(service, 1 / 60)
        assert fire_fx.pool.count_kind("fire") >= 1


class TestDraw:
    def test_u15_draw_safe_empty_and_full(self, screen: pygame.Surface) -> None:
        """U15：draw(renderer) 空池/满池均安全；无 font/资产路径可画。"""
        from pymc2.main import create_game

        game = create_game(screen, service=create_m2_battle(), projection="isometric")
        fx = FXDirector()
        fx.draw(game.renderer)  # 空池零 blit
        for index in range(PARTICLE_LIMIT):
            fx.pool.spawn("explosion", 100.0 + index * 2.0, 100.0 + index, 5.0, -5.0, 0.5, 5.0)
        game.renderer.set_particle_layer(fx)
        game.renderer.render(game.service, 0.0, 0.0)  # 满池绘制不抛
        assert True

    def test_u16_default_zero_coupling(self, screen: pygame.Surface) -> None:
        """U16：未 set_particle_layer → render 输出与基线逐字节一致（D6/D8）。"""
        from pymc2.main import create_game

        service = create_m2_battle()
        game = create_game(screen, service=service, projection="isometric")
        renderer = game.renderer
        renderer.set_particle_layer(None)  # 显式还原默认（create_game 已注入）
        renderer.render(service, 0.0, 0.0)
        baseline = pygame.image.tobytes(screen, "RGB")

        fx = FXDirector()
        fx.on_event("impact", {"will_hit": True, "impact_x": 640.0, "impact_y": 360.0})
        assert fx.pool.count > 0
        renderer.set_particle_layer(None)  # 池非空但未注入 → 输出仍与基线一致
        renderer.render(service, 0.0, 0.0)
        assert pygame.image.tobytes(screen, "RGB") == baseline

        empty_fx = FXDirector()
        renderer.set_particle_layer(empty_fx)  # 注入但池空 → 零 blit → 逐字节一致
        renderer.render(service, 0.0, 0.0)
        assert pygame.image.tobytes(screen, "RGB") == baseline
