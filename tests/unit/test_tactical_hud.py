"""W6 战术地图 + 信息窗口单元测试（W6_TEST_PLAN §2：U1-U16）。

纯函数与程序化绘制逐点断言：D3 仿射映射（U1-U3）、D2 烘焙（U4）、D1 槽位（U5）、
D5 叠加语义（U6-U9）、D6 信息窗口模型与布局（U10-U15）、空输入鲁棒（U16）。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.presentation import tactical_hud as th


def make_mech(mech_id: str = "px-01", faction: Faction = Faction.PLAYER, x: float = 640.0, y: float = 640.0) -> Mech:
    return Mech(mech_id, faction, x, y, weapon=Weapon("ppc", 25, 420.0, 2.0))


def make_base() -> pygame.Surface:
    base = pygame.Surface((th.MINIMAP_SIZE_PX, th.MINIMAP_SIZE_PX))
    base.fill((10, 60, 10))
    return base


@pytest.fixture()
def font() -> pygame.font.Font:
    pygame.font.init()
    return pygame.font.Font(None, 16)


# --- U1-U3：D3 仿射映射 ---


def test_u1_world_to_minimap_corners() -> None:
    assert th.world_to_minimap(0.0, 0.0) == (0, 0)
    px, py = th.world_to_minimap(1279.9, 1279.9)
    assert px <= 207 and py <= 207


def test_u2_world_to_minimap_linear_midpoint() -> None:
    assert th.world_to_minimap(640.0, 640.0) == (104, 104)


def test_u3_tile_center_mapping_error_within_fifth_tile() -> None:
    for index in range(20):
        world = index * 32 + 16.0
        px = th.world_to_minimap(world, world)[0]
        assert abs(px - world * th.MINIMAP_SIZE_PX / 1280) <= 1.04  # ≤0.2 tile（5.2px/tile）


# --- U4-U5：D2 烘焙 / D1 槽位 ---


def test_u4_bake_minimap_size_and_small_input() -> None:
    terrain = pygame.Surface((1280, 1280))
    assert th.bake_minimap(terrain).get_size() == (208, 208)
    small = pygame.Surface((640, 640))
    assert th.bake_minimap(small, y_offset=0).get_size() == (208, 208)


def test_u5_map_origin_with_panel_matches_fit_slot() -> None:
    assert th.MAP_SLOT_POS_FIT == (4, 556)  # buttonlayout1280.fit 实测槽位
    assert th.map_origin_with_panel((128, -48)) == (132, 508)


# --- U6-U9：D5 叠加语义 ---


def test_u6_overlay_does_not_mutate_base() -> None:
    base = make_base()
    before = pygame.image.tobytes(base, "RGB")
    screen = pygame.Surface((300, 300))
    th.draw_minimap_overlay(
        screen,
        origin=(0, 0),
        base=base,
        viewport_corners_world=[(0.0, 0.0), (1280.0, 0.0), (1280.0, 1280.0), (0.0, 1280.0)],
        units=[make_mech()],
        target=None,
    )
    assert pygame.image.tobytes(base, "RGB") == before


def test_u7_unit_dot_faction_and_wreck_colors() -> None:
    screen = pygame.Surface((208, 208))
    player = make_mech("px", Faction.PLAYER, 640.0, 640.0)
    enemy = make_mech("ev", Faction.ENEMY, 320.0, 320.0)
    wreck = make_mech("wx", Faction.PLAYER, 960.0, 960.0)
    wreck.chassis.apply_damage(MechLocation.CT, 999.0)
    assert not wreck.alive
    th.draw_minimap_overlay(
        screen,
        origin=(0, 0),
        base=make_base(),
        viewport_corners_world=[],
        units=[player, enemy, wreck],
        target=None,
    )
    assert screen.get_at((104, 104))[:3] == th._MINIMAP_PLAYER
    assert screen.get_at((52, 52))[:3] == th._MINIMAP_ENEMY  # 320×208/1280
    assert screen.get_at((156, 156))[:3] == th._MINIMAP_WRECK


def test_u8_target_star_gold_when_locked_only() -> None:
    screen = pygame.Surface((208, 208))
    enemy = make_mech("ev", Faction.ENEMY, 320.0, 320.0)
    th.draw_minimap_overlay(
        screen, origin=(0, 0), base=make_base(), viewport_corners_world=[], units=[enemy], target=enemy
    )
    assert screen.get_at((52, 52))[:3] == th._MINIMAP_TARGET
    screen_none = pygame.Surface((208, 208))
    th.draw_minimap_overlay(
        screen_none, origin=(0, 0), base=make_base(), viewport_corners_world=[], units=[enemy], target=None
    )
    assert screen_none.get_at((52, 52))[:3] != th._MINIMAP_TARGET


def test_u9_viewport_polygon_border_on_full_map() -> None:
    screen = pygame.Surface((208, 208))
    th.draw_minimap_overlay(
        screen,
        origin=(0, 0),
        base=make_base(),
        viewport_corners_world=[(0.0, 0.0), (1280.0, 0.0), (1280.0, 1280.0), (0.0, 1280.0)],
        units=[],
        target=None,
    )
    assert screen.get_at((104, 0))[:3] == th._MINIMAP_VIEW  # 上缘中点
    assert screen.get_at((0, 104))[:3] == th._MINIMAP_VIEW  # 左缘中点


# --- U10-U15：D6 信息窗口 ---


def sample_part(screen: pygame.Surface, location: MechLocation, dx: int) -> tuple[int, int, int]:
    rx, ry, rw, rh = th._PART_RECTS[location]
    x = th._PARTS_AREA[0] + rx + dx
    y = th._PARTS_AREA[1] + ry + 2
    return screen.get_at((x, y))[:3]


def fill_full(mech: Mech) -> None:
    """全部位置满甲满结构（占比条顶格，便于逐部位取样）。"""
    for part in mech.chassis.parts.values():
        part.armor = 100.0
        part.structure = 100.0


def test_u10_info_window_shows_all_eight_parts(font: pygame.font.Font) -> None:
    mech = make_mech()
    fill_full(mech)
    screen = pygame.Surface((208, 208))
    th.draw_info_window(screen, (0, 0), mech, font)
    for location in MechLocation:
        assert sample_part(screen, location, 2) == th._ARMOR_COLOR, location
        assert sample_part(screen, location, th._PART_RECTS[location][2] - 3) == th._STRUCTURE_COLOR, location


def test_u11_part_display_values_match_chassis(font: pygame.font.Font) -> None:
    mech = make_mech()
    displays = th.part_display(mech)
    for location, part in mech.chassis.parts.items():
        display = displays[location]
        assert display.armor == part.armor
        assert display.structure == part.structure
        assert display.destroyed == part.destroyed
        assert display.armor_cap >= 1 and display.structure_cap >= 1


def test_u12_destroyed_part_rendered_grey(font: pygame.font.Font) -> None:
    mech = make_mech()
    mech.chassis.parts[MechLocation.LT].structure = 0.0
    screen = pygame.Surface((208, 208))
    th.draw_info_window(screen, (0, 0), mech, font)
    rx, ry, rw, rh = th._PART_RECTS[MechLocation.LT]
    center = (
        th._PARTS_AREA[0] + rx + rw // 2,
        th._PARTS_AREA[1] + ry + rh // 2,
    )
    assert screen.get_at(center)[:3] == th._DESTROYED_COLOR


def test_u13_armor_and_structure_bars_distinct(font: pygame.font.Font) -> None:
    mech = make_mech()
    fill_full(mech)
    screen = pygame.Surface((208, 208))
    th.draw_info_window(screen, (0, 0), mech, font)
    assert sample_part(screen, MechLocation.CT, 2) == th._ARMOR_COLOR
    assert sample_part(screen, MechLocation.CT, th._PART_RECTS[MechLocation.CT][2] - 3) == th._STRUCTURE_COLOR
    assert th._ARMOR_COLOR != th._STRUCTURE_COLOR


def test_u14_weapon_lines_name_damage_heat() -> None:
    mech = make_mech()
    assert th.weapon_lines(mech) == ["ppc D25 H5"]


def test_u15_info_window_font_none_degrades(font: pygame.font.Font) -> None:
    mech = make_mech()
    fill_full(mech)
    screen = pygame.Surface((208, 208))
    th.draw_info_window(screen, (0, 0), mech, None)  # 不抛异常
    assert sample_part(screen, MechLocation.CT, 2) == th._ARMOR_COLOR  # 色块照画


def test_u16_overlay_empty_inputs_robust() -> None:
    screen = pygame.Surface((208, 208))
    th.draw_minimap_overlay(screen, origin=(0, 0), base=make_base(), viewport_corners_world=[], units=[], target=None)
    assert screen.get_at((0, 0))[:3] == th._MINIMAP_BORDER  # 边框仍绘制
