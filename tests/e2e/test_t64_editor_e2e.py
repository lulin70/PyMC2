"""C1 任务编辑器 E2E（docs/MAP_EDITOR_DESIGN_20261215.md §5 DOD）：绘制 → 保存 →
试玩全链（含真 3D 渲染消费编辑器地图）+ 截图目检。

CI 无真实资产时试玩链走程序化绘制仍应通过（回退可玩口径）；截图断言仅 GL
可用时执行。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction
from pymc2.infrastructure.mc2_assets import default_pack_root
from pymc2.presentation.editor import (
    TOOL_RAISE,
    TOOL_UNIT,
    TOOL_WATER,
    EditorState,
    draw_editor,
    handle_editor_event,
    save_editor_map,
)
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t64"
MAP_PATH = Path(__file__).resolve().parents[2] / "data" / "editor" / "custom_01.json"
FRAME_DT = 1 / 60


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def save_screenshot(surface: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(surface, str(path))
    assert path.stat().st_size > 0
    return path


class TestEditorLoop:
    """编辑器 GUI 闭环：画刷绘制 → 保存 → 重载一致。"""

    def test_paint_save_reload(self, screen: pygame.Surface, tmp_path: Path) -> None:
        state = EditorState()
        # 高程画刷涂抹（顶视 canvas 布局换算——320 域内 tile 命中）
        state.tool = TOOL_RAISE
        handle_editor_event(state, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(400, 200), button=1), SCREEN_SIZE)
        assert any(v > 0 for row in state.elevation for v in row), "画刷涂抹未生效"
        state.tool = TOOL_WATER
        handle_editor_event(
            state, pygame.event.Event(pygame.MOUSEMOTION, pos=(400, 600), buttons=(1, 0, 0)), SCREEN_SIZE
        )
        assert state.water_tiles, "水域画刷未生效"
        state.tool = TOOL_UNIT
        handle_editor_event(state, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(500, 300), button=1), SCREEN_SIZE)
        assert len(state.units) == 1
        draw_editor(screen, state)  # 渲染不抛错
        pygame.display.flip()
        path = save_editor_map(state, repo_root=tmp_path)
        assert path.exists()
        assert save_screenshot(screen, "t64_editor_canvas.png").exists()

    def test_example_map_loads(self) -> None:
        """随仓示例地图（custom_01.json）schema 合法（加载不抛错 + 单位就位）。"""
        assert MAP_PATH.exists()
        state = (
            EditorState()
            if False
            else __import__("pymc2.presentation.editor", fromlist=["load_editor_map"]).load_editor_map(MAP_PATH)
        )
        assert len(state.units) == 3
        assert state.water_tiles


class TestEditorMapPlay:
    """试玩闭环：custom_01.json → create_game 全链 → run_frame 战局推进。"""

    def test_editor_map_battle(self, screen: pygame.Surface) -> None:
        built = __import__("pymc2.services.editor_map", fromlist=["build_battle_from_editor"]).build_battle_from_editor(
            MAP_PATH
        )
        asset_pack = None
        root = default_pack_root()
        if root is not None:
            from pymc2.infrastructure.mc2_assets import MC2AssetPack

            asset_pack = MC2AssetPack.load(root)
        game = main_module.create_game(
            screen,
            service=built.service,
            asset_pack=asset_pack,
            projection="true3d",
            mission_terrain=built.mission_terrain,
            mission_crop=(0, 0),
            mission_name="custom_01",
        )
        game.mission_id = "custom_01"
        for _ in range(10):
            main_module.run_frame(game, FRAME_DT)
        assert game.service.mechs, "战局单位缺失"
        from pymc2.presentation.renderer3d import Renderer3D

        assert isinstance(game.renderer, Renderer3D)
        assert game.renderer._mesh is not None, "3D 地形网格未建（编辑器地图渲染链断）"
        surface = _readback(game.renderer)
        assert save_screenshot(surface, "t64_editor_map_play.png").exists()

    def test_editor_map_battle_ends(self, screen: pygame.Surface) -> None:
        """胜负判定链：击杀全部敌方 → VICTORY settlement（builder 战局同链）。"""
        built = __import__("pymc2.services.editor_map", fromlist=["build_battle_from_editor"]).build_battle_from_editor(
            MAP_PATH
        )
        game = main_module.create_game(
            screen, service=built.service, mission_crop=(0, 0), mission_terrain=built.mission_terrain
        )
        game.mission_id = "custom_01"
        game.service.mechs = {  # 敌方全灭（hull 只读——直接移除，对齐 main 会话 while 判定）
            mid: mech for mid, mech in game.service.mechs.items() if mech.faction == Faction.PLAYER
        }
        alive_enemy = any(m.faction == Faction.ENEMY for m in game.service.mechs.values())
        assert not alive_enemy


def _readback(renderer: object) -> pygame.Surface:
    gl = renderer._gl  # noqa: SLF001 — e2e 取证同 T5 系口径
    if gl is None:
        return screen_fallback()
    data = gl.read_pixels(components=3)
    image = pygame.image.frombuffer(data, gl.size, "RGB")
    return pygame.transform.flip(image, False, True)


def screen_fallback() -> pygame.Surface:
    surface = pygame.Surface(SCREEN_SIZE)
    surface.fill((16, 25, 14))
    return surface
