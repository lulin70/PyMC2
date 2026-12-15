"""任务编辑器 MVP（C1，docs/MAP_EDITOR_DESIGN_20261215.md）：顶视 canvas + 画刷 +
单位放置 + JSON 存取。

- ``EditorState``：40×40 tile 高程（0-3 逻辑域）+ 水域集 + 单位表 + 工具/画刷态；
- 绘制 = 高程 terrace 着色 + 水域蓝 + 单位方块（与 2D 渲染器配色同族）；
- 事件 = 左键涂抹（工具分派）+ 数字键工具切换 + S 保存 + ESC 退出；
- 存取 = ``data/editor/<name>.json``（save 钳制目录内——loadout_service 白名单
  先例；load 显式报错，schema 钳制防越界）。

依赖方向：editor 只读 domain/services（零战斗逻辑——纯数据编辑 + 存取），
试玩消费在 services/editor_map.py（builder 路径）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pygame

EDITOR_MAP_SIZE = 40  # 逻辑层 MAP_TILES 域（tile 级 40×40）
ELEVATION_MIN, ELEVATION_MAX = 0, 3  # ElevationGrid 逻辑域（2.18 crater 钳制同源）
EDITOR_DATA_DIRNAME = "data/editor"
_SAVE_SUFFIX = ".json"

# 工具编号（1-5 数字键切换；§4 交互表）
TOOL_RAISE, TOOL_LOWER, TOOL_WATER, TOOL_UNIT, TOOL_ERASE = 1, 2, 3, 4, 5
_TOOL_NAMES = {TOOL_RAISE: "raise", TOOL_LOWER: "lower", TOOL_WATER: "water", TOOL_UNIT: "unit", TOOL_ERASE: "erase"}
# 放置轮换序列（battle_service.create_m2_battle 同族 chassis；id 自动编号）
_PLACEMENT_CYCLE = ("px-01", "px-02", "ex-01")

# 高程 terrace 着色（0-3 级，与 2D 渲染器配色同族——观感一致）
_ELEVATION_COLORS = ((44, 74, 40), (64, 106, 52), (88, 132, 62), (116, 156, 76))
_WATER_COLOR = (46, 86, 148)
_UNIT_PLAYER_COLOR = (80, 200, 255)
_UNIT_ENEMY_COLOR = (230, 80, 80)
_GRID_LINE = (16, 20, 14)
_PANEL_BG = (24, 26, 30)
_PANEL_TEXT = (200, 210, 190)
_TILE_PX_MIN = 12  # canvas tile 最小像素（320 窗 ≈ 8px/tile——下限保护）


@dataclass
class EditorUnit:
    """编辑器单位记录（试玩消费域：id/chassis/世界坐标/阵营/朝向）。"""

    id: str
    chassis: str
    x: float
    y: float
    faction: str  # "player" | "enemy"
    heading: int = 0


@dataclass
class EditorState:
    """编辑器全部状态（保存/加载/试玩的单一数据源）。"""

    name: str = "custom_01"
    size: int = EDITOR_MAP_SIZE
    elevation: list[list[int]] = field(default_factory=lambda: [[0] * EDITOR_MAP_SIZE for _ in range(EDITOR_MAP_SIZE)])
    water_tiles: set[tuple[int, int]] = field(default_factory=set)
    units: list[EditorUnit] = field(default_factory=list)
    tool: int = TOOL_RAISE
    placement_index: int = 0  # T 键轮换指针（_PLACEMENT_CYCLE）
    _unit_seq: int = 1  # 放置单位自增序号（id 唯一性）
    _last_paint: tuple[int, int] | None = None  # 连续拖拽去重（同 tile 单次涂抹）

    @property
    def placement_chassis(self) -> str:
        """当前放置 chassis（T 键轮换）。"""
        return _PLACEMENT_CYCLE[self.placement_index % len(_PLACEMENT_CYCLE)]

    @property
    def tool_name(self) -> str:
        return _TOOL_NAMES.get(self.tool, "?")

    def next_placement_chassis(self) -> str:
        """T 键：轮换放置 chassis。"""
        self.placement_index = (self.placement_index + 1) % len(_PLACEMENT_CYCLE)
        return self.placement_chassis

    def paint(self, row: int, col: int) -> None:
        """当前工具涂抹单 tile（连续拖拽同 tile 去重）。"""
        if not (0 <= row < self.size and 0 <= col < self.size):
            return
        if self._last_paint == (row, col):
            return
        self._last_paint = (row, col)
        if self.tool == TOOL_RAISE:
            self.elevation[row][col] = min(ELEVATION_MAX, self.elevation[row][col] + 1)
        elif self.tool == TOOL_LOWER:
            self.elevation[row][col] = max(ELEVATION_MIN, self.elevation[row][col] - 1)
        elif self.tool == TOOL_WATER:
            self.water_tiles.add((row, col))
        elif self.tool == TOOL_UNIT:
            self._place_unit(row, col)
        elif self.tool == TOOL_ERASE:
            self.water_tiles.discard((row, col))
            self.units = [u for u in self.units if not self._unit_at_tile(u, row, col)]

    def _place_unit(self, row: int, col: int) -> None:
        """放置/挪动单位：tile 已有单位 → 挪到新位；无 → 新建（id 自增）。"""
        tile_center = ((col + 0.5) * 32.0, (row + 0.5) * 32.0)
        for unit in self.units:
            if self._unit_at_tile(unit, row, col):
                unit.x, unit.y = tile_center
                return
        chassis = self.placement_chassis
        faction = "enemy" if chassis.startswith("ex") else "player"
        self.units.append(
            EditorUnit(
                id=f"ed-{self._unit_seq:02d}",
                chassis=chassis,
                x=tile_center[0],
                y=tile_center[1],
                faction=faction,
            )
        )
        self._unit_seq += 1

    def _unit_at_tile(self, unit: EditorUnit, row: int, col: int) -> bool:
        """单位 → tile 归属（世界坐标反算，钳制域内）。"""
        return (int(unit.y // 32.0), int(unit.x // 32.0)) == (row, col)


# ---------------------------------------------------------------- 存取（JSON）


def editor_data_dir(repo_root: Path | None = None) -> Path:
    """编辑器地图目录（仓库根 data/editor；随仓找示例地图）。"""
    base = repo_root if repo_root is not None else Path(__file__).resolve().parents[2]
    return base / EDITOR_DATA_DIRNAME


def save_editor_map(state: EditorState, repo_root: Path | None = None, *, filename: str | None = None) -> Path:
    """保存编辑器地图（钳制 ``data/editor/`` 目录内——白名单口径）。

    filename 缺省 = state.name；含路径分隔符/``..`` 显式拒绝（越界防护）。"""
    raw = filename if filename is not None else state.name
    if not raw.endswith(_SAVE_SUFFIX):
        raw += _SAVE_SUFFIX
    candidate = Path(raw)
    if candidate.name != raw or ".." in candidate.parts:
        raise ValueError(f"编辑器文件名越界：{raw!r}（仅允许目录内纯文件名）")
    target = editor_data_dir(repo_root) / candidate
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "name": state.name,
        "size": state.size,
        "elevation": state.elevation,
        "water_tiles": sorted(state.water_tiles),
        "water": {"elevation_wu": 50.0, "frequency": 4.0, "amplitude_wu": 10.0, "alpha_depth_wu": 15.0},
        "units": [
            {"id": u.id, "chassis": u.chassis, "x": u.x, "y": u.y, "faction": u.faction, "heading": u.heading}
            for u in state.units
        ],
        "objects": [],
    }
    target.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return target


def load_editor_map(path: Path) -> EditorState:
    """加载编辑器地图（schema 钳制：size/elevation 域/水域坐标/单位白名单外字段
    保留直存——builder 侧做 chassis 白名单校验）。"""
    payload = json.loads(path.read_text(encoding="utf-8"))
    size = int(payload.get("size", EDITOR_MAP_SIZE))
    if size <= 0 or size > 128:
        raise ValueError(f"编辑器地图 size 非法：{size}")
    rows = payload.get("elevation")
    if not isinstance(rows, list) or len(rows) != size or any(len(r) != size for r in rows):
        raise ValueError(f"编辑器地图 elevation 形状非法（应 {size}×{size}）")
    elevation = [[max(ELEVATION_MIN, min(ELEVATION_MAX, int(v))) for v in row] for row in rows]
    water = {(int(r), int(c)) for r, c in payload.get("water_tiles", [])}
    water = {(r, c) for r, c in water if 0 <= r < size and 0 <= c < size}
    units = []
    for index, u in enumerate(payload.get("units", []), start=1):
        units.append(
            EditorUnit(
                id=str(u.get("id", f"ed-{index:02d}")),
                chassis=str(u.get("chassis", "px-01")),
                x=float(u.get("x", 32.0)),
                y=float(u.get("y", 32.0)),
                faction=str(u.get("faction", "player")),
                heading=int(u.get("heading", 0)),
            )
        )
    return EditorState(
        name=str(payload.get("name", path.stem)),
        size=size,
        elevation=elevation,
        water_tiles=water,
        units=units,
    )


# ---------------------------------------------------------------- 绘制/事件


def draw_editor(screen: pygame.Surface, state: EditorState) -> None:
    """编辑器顶视 canvas：tile 网格满屏铺 + 顶部工具栏（状态一行式）。"""
    width, height = screen.get_size()
    screen.fill(_GRID_LINE)
    tile_px = max(_TILE_PX_MIN, min(width, height - 34) // state.size)
    origin_x = (width - tile_px * state.size) // 2
    origin_y = 34 + (height - 34 - tile_px * state.size) // 2
    for row in range(state.size):
        for col in range(state.size):
            color = _ELEVATION_COLORS[state.elevation[row][col]]
            rect = pygame.Rect(origin_x + col * tile_px, origin_y + row * tile_px, tile_px - 1, tile_px - 1)
            screen.fill(color, rect)
            if (row, col) in state.water_tiles:
                screen.fill(_WATER_COLOR, rect)
    for unit in state.units:
        col = int(unit.x // 32.0)
        row = int(unit.y // 32.0)
        color = _UNIT_ENEMY_COLOR if unit.faction == "enemy" else _UNIT_PLAYER_COLOR
        cx = origin_x + col * tile_px + tile_px // 2
        cy = origin_y + row * tile_px + tile_px // 2
        pygame.draw.rect(screen, color, (cx - 5, cy - 5, 10, 10), 1)
    # 工具栏（顶部一行：工具/放置 chassis/单位数/保存提示）
    pygame.draw.rect(screen, _PANEL_BG, (0, 0, width, 32))
    font = pygame.font.Font(None, 20)
    text = (
        f"[{state.tool}] {state.tool_name}  place:{state.placement_chassis}  "
        f"units:{len(state.units)}  water:{len(state.water_tiles)}  "
        f"S:save {state.name}  ESC:quit"
    )
    screen.blit(font.render(text, True, _PANEL_TEXT), (8, 8))


def handle_editor_event(state: EditorState, event: pygame.event.Event, screen_size: tuple[int, int]) -> bool:
    """编辑器事件路由（screen_state="editor" 时先于战斗路由——mech_lab 先例）。

    返回 True = 事件已消费。左键拖拽涂抹（连续去重）、数字键工具、T 轮换、
    ESC 清除拖拽态（保存/退出由 main 组合根消费——state 纯数据无 IO 副作用）。"""
    canvas_top = 34
    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
        if event.pos[1] >= canvas_top:
            _paint_at(state, event.pos, screen_size)
            return True
        return False
    if event.type == pygame.MOUSEMOTION and event.buttons[0]:
        if event.pos[1] >= canvas_top:
            _paint_at(state, event.pos, screen_size)
            return True
        return False
    if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
        state._last_paint = None  # 拖拽结束（同 tile 可再次涂抹）
        return True
    if event.type == pygame.KEYDOWN:
        if event.key == pygame.K_1:
            state.tool = TOOL_RAISE
            return True
        if event.key == pygame.K_2:
            state.tool = TOOL_LOWER
            return True
        if event.key == pygame.K_3:
            state.tool = TOOL_WATER
            return True
        if event.key == pygame.K_4:
            state.tool = TOOL_UNIT
            return True
        if event.key == pygame.K_5:
            state.tool = TOOL_ERASE
            return True
        if event.key == pygame.K_t:
            state.next_placement_chassis()
            return True
        state._last_paint = None
    return False


def _paint_at(state: EditorState, pos: tuple[int, int], screen_size: tuple[int, int]) -> None:
    """屏幕坐标 → tile 涂抹（与 draw_editor 同布局换算——origin/tile_px 双源一致）。"""
    width, height = screen_size
    tile_px = max(_TILE_PX_MIN, min(width, height - 34) // state.size)
    origin_x = (width - tile_px * state.size) // 2
    origin_y = 34 + (height - 34 - tile_px * state.size) // 2
    col = (pos[0] - origin_x) // tile_px
    row = (pos[1] - origin_y) // tile_px
    state.paint(int(row), int(col))
