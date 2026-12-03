"""W6 战术地图 + 信息窗口 e2e（W6_TEST_PLAN §4：E1-E4，真实用户路径模拟）。

面板 fixture pack（test_v3 同款）跑真实战局切片：开局框选 → 信息窗口出现且数值
同源（E1）→ 自动交战受击部位数值下降（E2）→ 移动 + 相机平移三时刻单位点映射
（E3，isometric）→ 无选中回退差异 ⊆ 槽位矩形（E4，D9 口径）。截图存
docs/assets/uat_w6/。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest
from test_v3_ui_panel_slice import make_panel_pack

import pymc2.main as main_module
from pymc2.domain.entities.mech import MechLocation
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.tactical_hud import (
    _ARMOR_COLOR,
    _MINIMAP_ENEMY,
    _MINIMAP_PLAYER,
    _MINIMAP_WRECK,
    _PART_RECTS,
    _PARTS_AREA,
    _STRUCTURE_COLOR,
    map_origin_with_panel,
    part_display,
    weapon_lines,
    world_to_minimap,
)
from pymc2.services.battle_service import create_m2_battle

SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_w6"
SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
# px-01 出生 tile (6,10) 中心（P4/W5 切片同款坐标）。
PX01_SPAWN = (208.0, 336.0)
DOT_COLORS = (_MINIMAP_PLAYER, _MINIMAP_ENEMY, _MINIMAP_WRECK)


class SequenceRng:
    """交替随机源（W5 切片同款）：开火恒命中、部位恒 CT、非致死，交战节奏确定。"""

    def __init__(self) -> None:
        self._values = (0.0, 0.5)
        self._index = 0

    def random(self) -> float:
        value = self._values[self._index % len(self._values)]
        self._index += 1
        return value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


@pytest.fixture()
def game(tmp_path: Path) -> Iterator[main_module.Game]:
    """dummy 驱动真实战局 + 面板 fixture pack（缺省 top；E3 单开 isometric）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    service = create_m2_battle(rng=SequenceRng())
    yield main_module.create_game(screen, service=service, asset_pack=make_panel_pack(tmp_path))
    pygame.quit()


def save_screenshot(screen: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(screen, str(path))
    assert path.stat().st_size > 0
    return path


def part_pixel(game: main_module.Game, location: MechLocation, dx: int) -> tuple[int, int, int]:
    """信息窗口部位取样点（面板槽位原点 + 部件区偏移）。"""
    origin = map_origin_with_panel(game.renderer._panel_offset)
    rx, ry, _rw, _rh = _PART_RECTS[location]
    return game.screen.get_at((origin[0] + _PARTS_AREA[0] + rx + dx, origin[1] + _PARTS_AREA[1] + ry + 2))[:3]


def test_e1_select_shows_info_window_values_in_sync(game: main_module.Game) -> None:
    """E1：开局框选 → 信息窗口出现，8 部位/数值/武器列表与领域模型同源。"""
    main_module.run_frame(game, 1 / 60)
    assert game.service.select_at(*PX01_SPAWN)
    main_module.run_frame(game, 1 / 60)
    mech = game.service.selected
    assert mech is not None
    displays = part_display(mech)
    for location, part in mech.chassis.parts.items():
        assert displays[location].armor == part.armor
        assert displays[location].structure == part.structure
    assert len(weapon_lines(mech)) == len(mech.weapons) >= 1
    assert part_pixel(game, MechLocation.CT, 2) == _ARMOR_COLOR
    assert part_pixel(game, MechLocation.CT, 14) == _STRUCTURE_COLOR  # 右半条（w24 左右各 12）
    assert save_screenshot(game.screen, "e1_selected_info_window.png").exists()


def test_e2_auto_battle_damage_refreshes_next_frame(game: main_module.Game) -> None:
    """E2：自动交战选中机甲受击 → 部位余量下降（下一渲染帧呈现，FR-2.4）。"""
    main_module.run_frame(game, 1 / 60)
    # px-02 为 ex-01（射程 360）唯一射程内目标 → 选中它保证受击确定性
    assert game.service.select_at(272.0, 336.0)  # tile (8,10) 中心（create_m2_battle px-02 出生点）
    mech = game.service.selected
    assert mech is not None

    def total_remaining() -> float:
        return sum(part.armor + part.structure for part in mech.chassis.parts.values())

    before = total_remaining()
    for _ in range(600):  # ≤10s 战局推进，直至选中机甲受击
        main_module.run_frame(game, 1 / 60)
        if total_remaining() < before:
            break
    assert total_remaining() < before  # 受击确证
    displays = part_display(mech)
    for location, part in mech.chassis.parts.items():  # 下一渲染帧数值同源（FR-2.4）
        assert displays[location].armor == part.armor
        assert displays[location].structure == part.structure
    assert save_screenshot(game.screen, "e2_damage_refresh.png").exists()


def test_e3_movement_and_pan_mapping_within_two_tiles(tmp_path: Path) -> None:
    """E3：移动 + 相机平移三时刻——全体单位缩略图映射逐像素命中（≤2 tile 验收线）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        service = create_m2_battle(rng=SequenceRng())
        game = main_module.create_game(
            screen, service=service, asset_pack=make_panel_pack(tmp_path), projection="isometric"
        )
        main_module.run_frame(game, 1 / 30)
        px01 = game.service.get("px-01")
        assert px01 is not None
        game.service.move_mech("px-01", px01.x + 160.0, px01.y + 80.0)
        game.service.selected_ids = []  # D1：信息窗让位战术地图
        origin = map_origin_with_panel(game.renderer._panel_offset)
        for index, (cam_x, cam_y) in enumerate(((0.0, 0.0), (200.0, 100.0), (400.0, 200.0))):
            game.renderer.render(game.service, cam_x, cam_y)
            for unit in game.service.mechs.values():
                map_px, map_py = world_to_minimap(unit.x, unit.y)
                if unit.alive:
                    expected = _MINIMAP_PLAYER if unit.faction.value == "player" else _MINIMAP_ENEMY
                else:
                    expected = _MINIMAP_WRECK
                # 3×3 点内任一像素命中即映射成立（抗视野框线穿点的抽样重叠）。
                hit = any(
                    game.screen.get_at((origin[0] + map_px + dx, origin[1] + map_py + dy))[:3] == expected
                    for dx in (-1, 0, 1)
                    for dy in (-1, 0, 1)
                )
                assert hit, f"t{index}: {unit.id} 映射偏差超限"
            assert save_screenshot(game.screen, f"e3_pan_t{index + 1}.png").exists()
    finally:
        pygame.quit()


def test_e4_deselect_fallback_diff_within_slot(game: main_module.Game) -> None:
    """E4：无选中回退——信息窗口消失，全屏差异像素 ⊆ 槽位矩形（D9 口径）。"""
    main_module.run_frame(game, 1 / 60)
    assert game.service.select_at(*PX01_SPAWN)
    main_module.run_frame(game, 1 / 60)
    origin = map_origin_with_panel(game.renderer._panel_offset)
    rx, ry = origin
    stride = WINDOW_WIDTH_PX * 3
    base_backup = game.renderer._minimap_base
    # 基线 = W6 前现状（无战术地图/信息窗口）：_minimap_base 置 None 跳过组件绘制
    game.service.selected_ids = []
    game.renderer._minimap_base = None
    game.renderer.render(game.service, 0.0, 0.0)
    baseline = pygame.image.tobytes(game.screen, "RGB")
    game.renderer._minimap_base = base_backup
    game.renderer.render(game.service, 0.0, 0.0)
    after = pygame.image.tobytes(game.screen, "RGB")
    outside: list[tuple[int, int]] = []
    for y in range(WINDOW_HEIGHT_PX):
        row_s, row_d = baseline[y * stride : (y + 1) * stride], after[y * stride : (y + 1) * stride]
        if row_s == row_d:
            continue
        for x in range(WINDOW_WIDTH_PX):
            if row_s[x * 3 : x * 3 + 3] != row_d[x * 3 : x * 3 + 3] and not (rx <= x < rx + 208 and ry <= y < ry + 208):
                outside.append((x, y))
    assert outside == []  # 无选中回退：相对 W6 前现状的差异全部落在槽位矩形内（D9）
    assert save_screenshot(game.screen, "e4_deselected_map_back.png").exists()
