"""T-B 技术债消除单测（docs/TECH_DEBT_PLAN_20261206 批 T-B）：D1 移动目的地光标 +
D2 残骸终态无标识。SDL dummy 确定性渲染断言（程序断言与观感形态同源；e2e 截图
为人检证据，docs/assets/uat_tb/）。

D1 对照留痕：MC2 原版移动指示为目标点光标（角框/箭头族，落点选区语义）——官方帧
缺失走程序化近似路径（gap §7.1.1 D3 同口径）；替代 W4 存量叉形图标（12px 方框内
交叉线）。iso 透视缩放沿装饰/单位同源 _unit_depth_scale（水域足迹先例）。
D2 口径：原版残骸无标识——击毁/倒地期不绘名牌/血条（W7 destroy 像素钉采样不含
标识层，零扰动；改动前后 test_w7_camera_slice + test_p1a 全绿）。
"""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.presentation.renderer import (
    _HEALTH_BAR_HEIGHT,
    _LABEL_COLOR,
    _MOVE_MARKER_COLOR,
    _WRECK_COLOR,
    Renderer,
)
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (1280, 720)
_TILE = 32
_ASSET_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_tb"
# 血条配色（renderer._draw_health_bar 程序化几何，私有常量不 import——I4 先例）
_HEALTH_BG = (40, 16, 16)
_HEALTH_FILL = (80, 200, 80)


@pytest.fixture()
def screen() -> pytest.Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def _marker_service(mech_tile: tuple[int, int], target_tile: tuple[int, int]) -> BattleService:
    """单机甲选中 + 移动目标构局（标记探针隔离：机甲远离目标 tile）。"""
    service = BattleService()
    mech = Mech(
        "px-01",
        Faction.PLAYER,
        mech_tile[0] * _TILE + 16.0,
        mech_tile[1] * _TILE + 16.0,
        weapon=Weapon("ppc", 25, 420.0, 2.0),
    )
    service.add_mech(mech)
    mech.move_to(target_tile[0] * _TILE + 16.0, target_tile[1] * _TILE + 16.0)
    service.selected_ids = ["px-01"]
    return service


def _marker_bbox_width(surface: pygame.Surface, center: tuple[int, int], radius: int = 48) -> int:
    """探针盒内标记色像素包围盒宽（几何断言：角框跨度远大于存量叉形 12px）。"""
    cx, cy = center
    xs = [
        x
        for x in range(cx - radius, cx + radius + 1)
        for y in range(cy - radius, cy + radius + 1)
        if 0 <= x < surface.get_width()
        and 0 <= y < surface.get_height()
        and surface.get_at((x, y))[:3] == _MOVE_MARKER_COLOR
    ]
    assert xs, "探针盒内无目的地标记像素（标记未绘制/颜色漂移）"
    return max(xs) - min(xs) + 1


class TestD1MoveMarkerCursor:
    """D1 移动目的地光标：角框+箭头程序化近似 + iso 透视缩放（top 恒基准尺寸）。"""

    def test_top_marker_geometry_corner_brackets(self, screen: pygame.Surface) -> None:
        """top 投影：标记像素呈现且角框跨度 ≈20px 世界基准（替代叉形 12px 证据）。"""
        renderer = Renderer(screen)
        service = _marker_service((2, 2), (10, 6))
        renderer.render(service, 0.0, 0.0)
        center = renderer.world_to_screen(10 * _TILE + 16.0, 6 * _TILE + 16.0, 0.0, 0.0)
        width = _marker_bbox_width(screen, center)
        assert 18 <= width <= 26  # 角框基准半边 10px + 臂长 5px + 线宽 2px 包络

    def test_iso_marker_scales_with_depth(self, screen: pygame.Surface) -> None:
        """iso 透视缩放（DOD 断言）：远端目标标记包围盒显著小于近端（同相机同基准）。
        探针行取 cam(0,0) 锚点可视域内南北两行（iso 相机语义：cam 为屏幕锚点世界点）。"""
        renderer = Renderer(screen, projection="isometric")
        service = _marker_service((2, 2), (20, 8))  # 北行（远 → scale 小）
        renderer.render(service, 0.0, 0.0)
        far = renderer.world_to_screen(20 * _TILE + 16.0, 8 * _TILE + 16.0, 0.0, 0.0)
        assert 0 < far[0] < SCREEN_SIZE[0] and 0 < far[1] < SCREEN_SIZE[1]
        far_width = _marker_bbox_width(screen, far, radius=150)
        service_near = _marker_service((2, 12), (20, 13))  # 南行（近 → scale 大）
        renderer.render(service_near, 0.0, 0.0)
        near = renderer.world_to_screen(20 * _TILE + 16.0, 13 * _TILE + 16.0, 0.0, 0.0)
        assert 0 < near[0] < SCREEN_SIZE[0] and 0 < near[1] < SCREEN_SIZE[1]
        near_width = _marker_bbox_width(screen, near, radius=150)
        assert near_width > far_width + 4  # 透视缩放差（近大远小）
        _ASSET_DIR.mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, str(_ASSET_DIR / "tb_d1_move_marker_iso.png"))

    def test_top_marker_screenshot_evidence(self, screen: pygame.Surface) -> None:
        """top 路径同步升级留痕截图（目检证据：角框+箭头语义）。"""
        renderer = Renderer(screen)
        service = _marker_service((2, 2), (10, 6))
        renderer.render(service, 0.0, 0.0)
        _ASSET_DIR.mkdir(parents=True, exist_ok=True)
        pygame.image.save(screen, str(_ASSET_DIR / "tb_d1_move_marker_top.png"))
        assert (_ASSET_DIR / "tb_d1_move_marker_top.png").stat().st_size > 0


class TestD2WreckNoLabels:
    """D2 残骸终态：击毁不绘名牌/血条（原版残骸无标识口径）；存活单位标识保持。"""

    def test_wreck_has_no_label_or_health_bar(self, screen: pygame.Surface) -> None:
        service = BattleService()
        mech = Mech("px-01", Faction.PLAYER, 5 * _TILE + 16.0, 5 * _TILE + 16.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
        service.add_mech(mech)
        mech.take_damage(mech.max_hull)  # 全毁 → 残骸终态
        assert not mech.alive
        renderer = Renderer(screen)
        renderer.render(service, 0.0, 0.0)
        sx, sy = renderer.world_to_screen(mech.x, mech.y, 0.0, 0.0)
        # 标识层探针：机甲上方条带（名牌/血条绘制区）无标识色像素
        strip = [screen.get_at((x, y))[:3] for x in range(sx - 30, sx + 31) for y in range(sy - 46, sy - 18)]
        assert _LABEL_COLOR not in strip  # 无名牌
        assert _HEALTH_FILL not in strip and _HEALTH_BG not in strip  # 无血条
        # 残骸本体保持（W7 像素钉同源断言：残骸色可采样）
        body = [screen.get_at((x, y))[:3] for x in range(sx - 8, sx + 9) for y in range(sy - 8, sy + 9)]
        assert _WRECK_COLOR in body

    def test_alive_unit_keeps_label_and_health_bar(self, screen: pygame.Surface) -> None:
        service = BattleService()
        mech = Mech("px-01", Faction.PLAYER, 5 * _TILE + 16.0, 5 * _TILE + 16.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
        service.add_mech(mech)
        renderer = Renderer(screen)
        renderer.render(service, 0.0, 0.0)
        sx, sy = renderer.world_to_screen(mech.x, mech.y, 0.0, 0.0)
        # 名牌探针（存活 → 标识层保持；探针有效性互证）
        strip = [screen.get_at((x, y))[:3] for x in range(sx - 30, sx + 31) for y in range(sy - 46, sy - 18)]
        assert _LABEL_COLOR in strip
        bar_row = sy - 12 - 10 + _HEALTH_BAR_HEIGHT // 2  # 血条中线（sy - half - 10 起）
        assert screen.get_at((sx - 10, bar_row))[:3] in (_HEALTH_BG, _HEALTH_FILL)
