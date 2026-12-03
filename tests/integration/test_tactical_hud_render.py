"""W6 战术地图 + 信息窗口集成测试（W6_TEST_PLAN §3：I1-I6）。

双投影 × 双面板态矩阵 + D9 回归钉（差异像素 ⊆ 槽位矩形）+ 底图随地形重建 +
受击同帧刷新（FR-2.4 零事件通道语义）。"""

from __future__ import annotations

from types import SimpleNamespace

import pygame
import pytest

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX, Renderer
from pymc2.presentation.tactical_hud import MINIMAP_SIZE_PX, map_origin_with_panel
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
FALLBACK_ORIGIN = (8, WINDOW_HEIGHT_PX - MINIMAP_SIZE_PX - 8)


def make_service() -> BattleService:
    service = BattleService()
    service.add_mech(Mech("px-01", Faction.PLAYER, 300.0, 300.0, weapon=Weapon("ppc", 25, 420.0, 2.0)))
    service.add_mech(Mech("ev-01", Faction.ENEMY, 800.0, 500.0, weapon=Weapon("ppc", 25, 420.0, 2.0)))
    return service


def fake_panel(renderer: Renderer) -> None:
    """面板模式假件：_draw_panel/_draw_tactical_hud 只消费 None 判定与槽位锚点字段。"""
    renderer._panel = pygame.Surface((1077, 223))
    renderer._layout = SimpleNamespace(
        canvas_origin=(0, 0),
        canvas_size=(1077, 223),
        pieces=(),
        rp_text_pos=None,
        help_text_pos=None,
        dropteam_origin=None,
        dropteam_stride=160,
        compalette_top_pos=None,
    )


def slot_rect(renderer: Renderer) -> tuple[int, int, int, int]:
    origin = map_origin_with_panel(renderer._panel_offset)
    return (origin[0], origin[1], MINIMAP_SIZE_PX, MINIMAP_SIZE_PX)


def diff_outside_rect(
    before: bytes, after: bytes, width: int, rect: tuple[int, int, int, int]
) -> list[tuple[int, int]]:
    """逐像素 diff，返回落在 rect 外的差异点（空列表 = D9 口径满足）。"""
    rx, ry, rw, rh = rect
    outside: list[tuple[int, int]] = []
    stride = width * 3
    for y in range(WINDOW_HEIGHT_PX):
        row_b, row_a = before[y * stride : (y + 1) * stride], after[y * stride : (y + 1) * stride]
        if row_b == row_a:
            continue
        for x in range(width):
            if row_b[x * 3 : x * 3 + 3] != row_a[x * 3 : x * 3 + 3] and not (rx <= x < rx + rw and ry <= y < ry + rh):
                outside.append((x, y))
    return outside


@pytest.fixture()
def top_renderer() -> Renderer:
    pygame.init()
    return Renderer(pygame.Surface(SCREEN_SIZE))


# --- I1/I2：双投影输出（采样底边中点：视野框线止于 y=117，不与底边框重叠）---


def test_i1_top_mode_draws_minimap_in_fallback(top_renderer: Renderer) -> None:
    top_renderer.render(make_service(), 0.0, 0.0)
    origin_x, origin_y = FALLBACK_ORIGIN
    assert top_renderer.screen.get_at((origin_x + 104, origin_y + MINIMAP_SIZE_PX - 1))[:3] == (140, 140, 140)


def test_i2_isometric_mode_draws_minimap_in_fallback() -> None:
    pygame.init()
    renderer = Renderer(pygame.Surface(SCREEN_SIZE), projection="isometric")
    renderer.render(make_service(), 0.0, 0.0)
    origin_x, origin_y = FALLBACK_ORIGIN
    assert renderer.screen.get_at((origin_x + 104, origin_y + MINIMAP_SIZE_PX - 1))[:3] == (140, 140, 140)


# --- I3：回退 HUD 状态行仍可读（叠在地图之上）---


def test_i3_fallback_hud_status_line_visible(top_renderer: Renderer) -> None:
    service = make_service()
    service.selected_ids = ["px-01"]
    top_renderer.render(service, 0.0, 0.0)
    x, y = 8, WINDOW_HEIGHT_PX - 26
    assert any(top_renderer.screen.get_at((x + dx, y + dy))[0] > 200 for dx in range(300) for dy in range(16))


# --- I4：D9 回归钉（面板模式，无选中，差异 ⊆ 槽位矩形）---


def test_i4_panel_mode_no_selection_diff_within_slot(top_renderer: Renderer) -> None:
    fake_panel(top_renderer)
    service = make_service()
    top_renderer._minimap_base = None
    top_renderer.render(service, 0.0, 0.0)
    before = pygame.image.tobytes(top_renderer.screen, "RGB")
    top_renderer._minimap_base = pygame.Surface((MINIMAP_SIZE_PX, MINIMAP_SIZE_PX))
    top_renderer.render(service, 0.0, 0.0)
    after = pygame.image.tobytes(top_renderer.screen, "RGB")
    assert diff_outside_rect(before, after, WINDOW_WIDTH_PX, slot_rect(top_renderer)) == []


# --- I5：底图随地形重建（W4 读档路径）---


def test_i5_minimap_base_rebuilt_on_terrain_rebuild(top_renderer: Renderer) -> None:
    base_before = top_renderer._minimap_base
    assert base_before is not None
    rows = [[0] * 40 for _ in range(40)]
    rows[10][10] = 3
    top_renderer.rebuild_terrain(ElevationGrid(rows))
    assert top_renderer._minimap_base is not base_before
    assert top_renderer._minimap_base is not None
    assert top_renderer._minimap_base.get_size() == (MINIMAP_SIZE_PX, MINIMAP_SIZE_PX)


# --- I6：受击同帧刷新（FR-2.4，D7 零事件通道）---


def test_i6_damage_reflects_in_same_frame(top_renderer: Renderer) -> None:
    from pymc2.presentation import tactical_hud as th

    fake_panel(top_renderer)
    service = make_service()
    service.selected_ids = ["px-01"]
    origin = map_origin_with_panel(top_renderer._panel_offset)

    def ct_armor_pixel() -> tuple[int, int, int]:
        rx, ry, _rw, _rh = th._PART_RECTS[MechLocation.CT]
        return top_renderer.screen.get_at(
            (origin[0] + th._PARTS_AREA[0] + rx + 2, origin[1] + th._PARTS_AREA[1] + ry + 2)
        )[:3]

    top_renderer.render(service, 0.0, 0.0)
    assert ct_armor_pixel() == th._ARMOR_COLOR
    mech = service.get("px-01")
    assert mech is not None
    mech.chassis.parts[MechLocation.CT].armor = 0.0  # 同帧受击（无事件通道，D7）
    top_renderer.render(service, 0.0, 0.0)  # 同一渲染帧内呈现新值
    assert ct_armor_pixel() == th._PART_BG
