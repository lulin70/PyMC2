"""A2 弹道飞行体单测（缺口弥补总方案 A2 波）。

官方口径：WeaponBolt 三形态（weaponbolt.h:53-84 直源语义）——ENERGY beam
（isBeam/beamDuration/beamWiggle）、BALLISTIC 拉长弹体（projLength/bulgeWidth）、
MISSILE 弹体+尾焰（arcEffect 留痕）；Effects.csv trail/flare 列语义 → 拖尾分色
+ fire 枪口焰（RGB 程序化口径——bolt .obj 未解析，A2 裁决留痕）。"""

from __future__ import annotations

from types import SimpleNamespace

import pygame
import pytest

from pymc2.domain.entities.mech import WeaponType
from pymc2.domain.systems.ballistic import Projectile
from pymc2.presentation.particles import (
    MUZZLE_FLARE_COUNT,
    TRAIL_COLOR_BY_WTYPE,
    FXDirector,
)


def _projectile(wtype: WeaponType, x: float = 100.0, y: float = 100.0, attacker_id: str = "a") -> Projectile:
    return Projectile(
        attacker_id=attacker_id,
        target_id="b",
        x=x,
        y=y,
        impact_x=300.0,
        impact_y=100.0,
        damage=10,
        will_hit=True,
        wtype=wtype,
    )


class TestTrailColorByWtype:
    def test_trail_color_energy(self) -> None:
        """拖尾按弹种分色：ENERGY 弹丸 trail 粒色 = beam 青同族。"""
        fx = FXDirector()
        service = SimpleNamespace(projectiles=[_projectile(WeaponType.ENERGY)], mechs={})
        fx.update(service, 0.016)  # type: ignore[arg-type]
        assert fx.pool.count_kind("trail") == 1
        assert fx.pool.color[0] == TRAIL_COLOR_BY_WTYPE["ENERGY"]

    def test_trail_color_missile(self) -> None:
        """MISSILE 弹丸拖尾灰橙烟；BALLISTIC 黄（存量 trail 同族）。"""
        fx = FXDirector()
        service = SimpleNamespace(
            projectiles=[_projectile(WeaponType.MISSILE), _projectile(WeaponType.BALLISTIC)],
            mechs={},
        )
        fx.update(service, 0.016)  # type: ignore[arg-type]
        assert fx.pool.count_kind("trail") == 2
        colors = {fx.pool.color[i] for i in range(fx.pool.count)}
        assert colors == {TRAIL_COLOR_BY_WTYPE["MISSILE"], TRAIL_COLOR_BY_WTYPE["BALLISTIC"]}


class TestMuzzleFlare:
    def test_fire_event_flare_burst(self) -> None:
        """fire 事件枪口焰：MUZZLE_FLARE_COUNT 粒小爆发，按 wtype 分色。"""
        fx = FXDirector()
        fx.on_event("fire", {"x": 100.0, "y": 100.0, "wtype": "ENERGY"})
        assert fx.pool.count_kind("explosion") == MUZZLE_FLARE_COUNT
        assert fx.pool.color[0] == TRAIL_COLOR_BY_WTYPE["ENERGY"]
        assert fx.pool.max_life[0] <= 0.2  # 短寿命闪现（flare 语义）

    def test_fire_event_unknown_wtype_noop(self) -> None:
        """wtype 缺失/未知 → 零爆发（防御口径，不抛异常）。"""
        fx = FXDirector()
        fx.on_event("fire", {"x": 100.0, "y": 100.0})
        fx.on_event("fire", {"x": 100.0, "y": 100.0, "wtype": "UNKNOWN"})
        assert fx.pool.count == 0

    def test_fire_flare_transient(self) -> None:
        """枪口焰瞬散：推进 0.25s 后全灭（不与 impact 爆炸混淆）。"""
        fx = FXDirector()
        fx.on_event("fire", {"x": 100.0, "y": 100.0, "wtype": "BALLISTIC"})
        assert fx.pool.count == MUZZLE_FLARE_COUNT
        fx.pool.update(0.25)
        assert fx.pool.count == 0


class TestBoltDraw:
    @pytest.fixture()
    def screen(self) -> pygame.Surface:
        pygame.init()
        try:
            return pygame.display.set_mode((320, 240))
        finally:
            pass

    def test_three_wtype_draw_safe(self, screen: pygame.Surface) -> None:  # noqa: ARG002
        """三弹种绘制路径安全（beam 缺发射者退化亮点；胶囊/尾焰不越界）。"""
        from pymc2.main import create_game

        game = create_game(screen, projection="top", asset_pack=None)
        service = game.service
        uid = next(iter(service.mechs))  # 真实发射者 → beam 双层线束全路径
        service.projectiles = [
            _projectile(WeaponType.ENERGY, x=160.0, y=120.0, attacker_id=uid),
            _projectile(WeaponType.BALLISTIC, x=160.0, y=60.0),
            _projectile(WeaponType.MISSILE, x=160.0, y=180.0),
        ]
        game.renderer.render(service, 0.0, 0.0)  # 不抛即通过（像素目检交 e2e uat_a2）

    def test_beam_degrades_without_attacker(self, screen: pygame.Surface) -> None:  # noqa: ARG002
        """beam 发射者已毁/不在场 → 弹丸亮点退化路径（不抛异常）。"""
        from pymc2.main import create_game

        game = create_game(screen, projection="top", asset_pack=None)
        service = game.service
        service.projectiles = [_projectile(WeaponType.ENERGY)]
        game.renderer.render(service, 0.0, 0.0)
