"""C1 任务编辑器单测（docs/MAP_EDITOR_DESIGN_20261215.md §5 DOD）：state 操作/
存取往返/越界防护/builder 构建/试玩战局语义。"""

from __future__ import annotations

import json
from pathlib import Path

import pygame
import pytest

from pymc2.domain.entities.mech import Faction
from pymc2.presentation.editor import (
    TOOL_ERASE,
    TOOL_RAISE,
    TOOL_UNIT,
    TOOL_WATER,
    EditorState,
    handle_editor_event,
    load_editor_map,
    save_editor_map,
)
from pymc2.services.editor_map import EditorMapError, build_battle_from_editor


@pytest.fixture()
def _pygame() -> None:
    pygame.init()
    pygame.display.set_mode((320, 240))


def _state() -> EditorState:
    return EditorState()


class TestEditorState:
    """画刷/放置/擦除语义（state 纯数据）。"""

    def test_raise_lower_clamped(self) -> None:
        state = _state()
        state.tool = TOOL_RAISE
        state.paint(5, 5)
        state.paint(5, 5)  # 连续去重（同 tile 不重复抬升）
        assert state.elevation[5][5] == 1
        state._last_paint = None
        state.paint(5, 5)
        assert state.elevation[5][5] == 2
        for _ in range(5):
            state._last_paint = None
            state.paint(5, 5)
        assert state.elevation[5][5] == 3  # 顶钳制
        state.tool = 2  # TOOL_LOWER
        for _ in range(5):
            state._last_paint = None
            state.paint(5, 5)
        assert state.elevation[5][5] == 0  # 底钳制

    def test_water_and_erase(self) -> None:
        state = _state()
        state.tool = TOOL_WATER
        state.paint(3, 4)
        assert (3, 4) in state.water_tiles
        state._last_paint = None  # 换工具重置去重（真实路径 mouseup 复位同语义）
        state.tool = TOOL_UNIT
        state.paint(3, 4)  # 同 tile 放置单位
        assert len(state.units) == 1
        state.tool = TOOL_ERASE
        state._last_paint = None
        state.paint(3, 4)
        assert (3, 4) not in state.water_tiles
        assert len(state.units) == 0  # 单位随擦除移除

    def test_unit_placement_cycle_and_move(self) -> None:
        state = _state()
        state.tool = TOOL_UNIT
        state.paint(10, 10)
        state.paint(11, 11)
        assert len(state.units) == 2  # 两 tile 两单位
        assert state.units[0].faction == "player"  # px-01
        state.next_placement_chassis()  # → px-02
        state.paint(20, 20)
        assert state.units[2].chassis == "px-02" and state.units[2].faction == "player"
        state.paint(20, 20)  # 同 tile 再涂抹 → 挪动语义（不新建）
        assert len(state.units) == 3

    def test_key_tool_routing(self) -> None:
        state = _state()
        handle_editor_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_4), (320, 240))
        assert state.tool == TOOL_UNIT
        handle_editor_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_t), (320, 240))
        assert state.placement_chassis == "px-02"

    def test_paint_out_of_bounds_noop(self) -> None:
        state = _state()
        state.tool = TOOL_RAISE
        state.paint(-1, 0)
        state.paint(0, 99)
        assert all(v == 0 for row in state.elevation for v in row)


class TestSaveLoad:
    """存取往返 + 越界防护 + schema 钳制。"""

    def test_roundtrip(self, tmp_path: Path) -> None:
        state = _state()
        state.tool = TOOL_RAISE
        for c in range(3):
            state._last_paint = None
            state.paint(2, c)
        state.tool = TOOL_WATER
        state.paint(8, 9)
        state.tool = TOOL_UNIT
        state.paint(15, 15)
        path = save_editor_map(state, repo_root=tmp_path)
        assert path.exists() and path.parent.name == "editor"
        loaded = load_editor_map(path)
        assert loaded.elevation == state.elevation
        assert loaded.water_tiles == state.water_tiles
        assert [u.id for u in loaded.units] == [u.id for u in state.units]

    def test_filename_traversal_rejected(self, tmp_path: Path) -> None:
        state = _state()
        with pytest.raises(ValueError, match="越界"):
            save_editor_map(state, repo_root=tmp_path, filename="../evil")
        with pytest.raises(ValueError, match="越界"):
            save_editor_map(state, repo_root=tmp_path, filename="sub/dir/x")

    def test_load_schema_clamps(self, tmp_path: Path) -> None:
        path = tmp_path / "data" / "editor" / "clamped.json"
        path.parent.mkdir(parents=True)
        rows = [[9] * 3 for _ in range(3)]  # 9 越界 → 钳 3
        path.write_text(json.dumps({"name": "clamped", "size": 3, "elevation": rows, "units": []}))
        loaded = load_editor_map(path)
        assert loaded.elevation[0][0] == 3 and loaded.size == 3

    def test_load_bad_size_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "bad.json"
        path.write_text(json.dumps({"size": 999, "elevation": []}))
        with pytest.raises(ValueError, match="size"):
            load_editor_map(path)


class TestEditorBuilder:
    """试玩链：JSON → BattleService（白名单/上限/胜负语义）。"""

    def test_build_and_play(self, tmp_path: Path) -> None:
        path = tmp_path / "data" / "editor" / "play.json"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "name": "play",
                    "size": 40,
                    "elevation": [[0] * 40 for _ in range(40)],
                    "water_tiles": [[30, 5], [30, 6]],
                    "units": [
                        {"id": "px-01", "chassis": "px-01", "x": 640.0, "y": 640.0, "faction": "player"},
                        {"id": "ex-01", "chassis": "ex-01", "x": 704.0, "y": 576.0, "faction": "enemy"},
                    ],
                }
            )
        )
        built = build_battle_from_editor(path)
        assert set(built.service.mechs) == {"px-01", "ex-01"}
        assert built.service.elevation is not None
        assert (5, 30) in built.water_tiles  # (col, row) mesh 约定（JSON [row, col] 反转）
        mt = built.mission_terrain
        assert mt.terrain.tiles[30][5].water is True  # 水域旗标 → 3D 水面 pass
        assert mt.terrain.tiles[0][0].elevation == 0.0
        mechs = list(built.service.mechs.values())
        assert mechs[0].faction == Faction.PLAYER and mechs[1].faction == Faction.ENEMY

    def test_empty_chassis_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "badchassis.json"
        path.write_text(
            json.dumps(
                {
                    "size": 40,
                    "elevation": [[0] * 40 for _ in range(40)],
                    "units": [{"chassis": "  ", "x": 100.0, "y": 100.0, "faction": "player"}],
                }
            )
        )
        with pytest.raises(EditorMapError, match="chassis 为空"):
            build_battle_from_editor(path)

    def test_unknown_chassis_falls_back(self, tmp_path: Path) -> None:
        """未知 chassis 软回退（复刻缺失回退原则——逻辑层照常构建）。"""
        path = tmp_path / "soft.json"
        path.write_text(
            json.dumps(
                {
                    "size": 40,
                    "elevation": [[0] * 40 for _ in range(40)],
                    "units": [
                        {"chassis": "mech-zilla", "x": 100.0, "y": 100.0, "faction": "player"},
                        {"chassis": "ex-01", "x": 200.0, "y": 100.0, "faction": "enemy"},
                    ],
                }
            )
        )
        built = build_battle_from_editor(path)
        assert set(built.service.mechs) == {"ed-01", "ed-02"}

    def test_no_units_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.json"
        path.write_text(json.dumps({"size": 40, "elevation": [[0] * 40 for _ in range(40)], "units": []}))
        with pytest.raises(EditorMapError, match="无单位"):
            build_battle_from_editor(path)
