"""P1-A terrace 渲染单测：版面偏移数学 / 崖壁出现条件 / y 排序权重 / HUD ELEV / CLI 开关。

V1.2（用户反馈「高度看不出来」）：STEP 16px + 顶面分级提亮（ADD）+ 北缘亮脚线 + 东/西缘暗条——
顶面颜色断言改用同款 BLEND_RGB_ADD 复刻（_tinted），新增脚线/侧缘/提亮用例。
"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.elevation import ELEVATION_MAX, ElevationGrid
from pymc2.domain.entities.mech import MAP_SIZE_PX, MAP_TILES, TILE_SIZE_PX, Faction, Mech
from pymc2.main import _apply_terrain, parse_args
from pymc2.presentation.renderer import (
    _CLIFF_SHADE_MAX,
    _CLIFF_SHADE_PER_LEVEL,
    _TINT_PER_LEVEL,
    ELEVATION_STEP_PX,
    Renderer,
    _tile_color,
)
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (1280, 720)
TOP_OFFSET = ELEVATION_MAX * ELEVATION_STEP_PX  # terrace 版面顶部预留（48px）


def _tinted(color: tuple[int, int, int], lift: int) -> tuple[int, int, int]:
    """顶面分数提亮复刻（M2 五轮：lift = round(_TINT_PER_LEVEL×re)，连续无档位）。"""
    probe = pygame.Surface((1, 1))
    probe.fill(color)
    probe.fill((lift, lift, lift), special_flags=pygame.BLEND_RGB_ADD)
    return probe.get_at((0, 0))[:3]


def _grad_lift(renderer: Renderer, tile: tuple[int, int], dx: int, dy: int) -> int:
    """M2 六轮：顶点插值渐变提亮期望——从 renderer._vertex_tint 同源取样。

    (dx, dy) = 采样点在 tile 内的世界偏移（顶面 blit 按世界 rect 采样提亮图）。"""
    wx = tile[0] * TILE_SIZE_PX + dx
    wy = tile[1] * TILE_SIZE_PX + dy
    assert renderer._vertex_tint is not None
    return renderer._vertex_tint.get_at((wx, wy)).r


def _lit(color: tuple[int, int, int], add: int) -> tuple[int, int, int]:
    """W4 方向光修正复刻：ADD/SUB 饱和语义（与 renderer 逐 tile fill 同口径）。"""
    return tuple(max(0, min(255, c + add)) for c in color)


def _cliff_shaded(color: tuple[int, int, int], shade: int) -> tuple[int, int, int]:
    """W4 崖壁阴影复刻：BLEND_SUB 加深（shade 直传，M2 五轮分数高差语义）。"""
    return tuple(max(0, c - shade) for c in color)


def _grid(elev: dict[tuple[int, int], int]) -> ElevationGrid:
    rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
    for (x, y), value in elev.items():
        rows[y][x] = value
    return ElevationGrid(rows)


def _mech_at(tile: tuple[int, int], mech_id: str = "px-01") -> Mech:
    return Mech(
        mech_id,
        Faction.PLAYER,
        tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2,
        tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2,
    )


def _distinct_color_tile() -> tuple[int, int]:
    """找颜色与南北邻都不同的 tile（哈希微扰动下几乎必有，确定性检索）。"""
    for tile_y in range(1, MAP_TILES - 1):
        for tile_x in range(MAP_TILES):
            if _tile_color(tile_x, tile_y) != _tile_color(tile_x, tile_y - 1) and _tile_color(
                tile_x, tile_y
            ) != _tile_color(tile_x, tile_y + 1):
                return (tile_x, tile_y)
    raise AssertionError("no distinct-color tile for bake assertions")


class _RecordingFont:
    """记录 render 文本的字体包装（委托真字体；断言 HUD 状态行内容）。"""

    def __init__(self, real: pygame.font.Font, texts: list[str]) -> None:
        self._real = real
        self._texts = texts

    def render(self, text: str, *args: object, **kwargs: object) -> pygame.Surface:
        self._texts.append(text)
        return self._real.render(text, *args, **kwargs)  # type: ignore[arg-type]


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


class TestFlatZeroChange:
    def test_flat_grid_byte_identical_to_no_grid(self, screen: pygame.Surface) -> None:
        """flat 网格渲染与未注入高程逐字节一致（硬约束：默认战局输出零改动）。"""
        renderer_plain = Renderer(screen)
        renderer_flat = Renderer(screen, elevation=ElevationGrid.flat())
        assert renderer_plain._terrain_y_offset == 0
        assert renderer_flat._terrain_y_offset == 0
        service = BattleService()
        mech = _mech_at((6, 10))
        service.add_mech(mech)
        service.selected_ids = [mech.id]  # 选中态含 HUD ELEV 追加路径
        renderer_plain.render(service, 0, 0)
        plain = pygame.image.tobytes(screen, "RGB")
        renderer_flat.render(service, 0, 0)
        assert pygame.image.tobytes(screen, "RGB") == plain

    def test_no_grid_hud_elev_zero(self, screen: pygame.Surface) -> None:
        renderer = Renderer(screen)
        assert renderer._font is not None
        texts: list[str] = []
        renderer._font = _RecordingFont(renderer._font, texts)  # type: ignore[assignment]
        service = BattleService()
        mech = _mech_at((6, 10))
        service.add_mech(mech)
        service.selected_ids = [mech.id]
        renderer.render(service, 0, 0)
        assert any("ELEV: 0" in t for t in texts)

    def test_no_selection_no_elev_segment(self, screen: pygame.Surface) -> None:
        renderer = Renderer(screen)
        assert renderer._font is not None
        texts: list[str] = []
        renderer._font = _RecordingFont(renderer._font, texts)  # type: ignore[assignment]
        service = BattleService()
        service.add_mech(_mech_at((6, 10)))
        renderer.render(service, 0, 0)
        assert all("ELEV" not in t for t in texts)


class TestTerraceBake:
    def test_hills_surface_size_and_offset(self, screen: pygame.Surface) -> None:
        renderer = Renderer(screen, elevation=_grid({(5, 5): 2}))
        assert renderer._terrain.get_size() == (MAP_SIZE_PX, MAP_SIZE_PX + TOP_OFFSET)
        assert renderer._terrain_y_offset == TOP_OFFSET

    def test_top_face_shifts_up_into_north_neighbor(self, screen: pygame.Surface) -> None:
        """顶面 = tile 纹理上移 re*STEP 并按圆整档提亮（M2 五轮平滑高程语义）。"""
        hx, hy = _distinct_color_tile()
        renderer = Renderer(screen, elevation=_grid({(hx, hy): 2}))
        re = renderer._render_elevation((hx, hy))  # 孤丘 2 级 → 平滑 1.0
        shift = re * ELEVATION_STEP_PX
        sample_surface_y = round(hy * TILE_SIZE_PX - shift + TOP_OFFSET + 4)  # 顶面内（避开脚线 2px）
        assert renderer._terrain.get_at((hx * TILE_SIZE_PX + 16, sample_surface_y))[:3] == _tinted(
            _tile_color(hx, hy),
            _grad_lift(renderer, (hx, hy), 16, 4),  # M2 六轮：顶点插值渐变
        )
        flat = Renderer(screen)._terrain
        # 上移覆盖槽位（面顶 − 版面预留）原图 = 北邻纹理（shift 语义对照）
        assert flat.get_at((hx * TILE_SIZE_PX + 16, sample_surface_y - TOP_OFFSET))[:3] == _tile_color(hx, hy - 1)

    def test_top_face_brighter_than_untinted(self, screen: pygame.Surface) -> None:
        """分级提亮可感知：丘陵顶面亮度严格高于原纹理（「高度看不出来」回归钉）。"""
        hx, hy = _distinct_color_tile()
        renderer = Renderer(screen, elevation=_grid({(hx, hy): 2}))
        re = renderer._render_elevation((hx, hy))
        sample_surface_y = round(hy * TILE_SIZE_PX - re * ELEVATION_STEP_PX + TOP_OFFSET + 20)
        got = renderer._terrain.get_at((hx * TILE_SIZE_PX + 16, sample_surface_y))[:3]
        raw = _tile_color(hx, hy)
        assert sum(got) > sum(raw)

    def test_single_hill_smoothed_slope(self, screen: pygame.Surface) -> None:
        """M2 五轮（顶点插值语义）：孤丘中心 re = (4×2+0)/8 = 1.0，邻格 0.25——
        单丘呈缓坡（分数 shift），不再整块 32px 抬升（棋盘感退役钉）。"""
        hx, hy = _distinct_color_tile()
        renderer = Renderer(screen, elevation=_grid({(hx, hy): 2}))
        assert renderer._render_elevation((hx, hy)) == 1.0
        assert renderer._render_elevation((hx, hy + 1)) == 0.25
        flat_grid = _grid({(hx, hy): 0})
        flat_renderer = Renderer(screen, elevation=flat_grid)
        assert flat_renderer._render_elevation((hx, hy)) == 0.0  # 平坦区渲染输出不变

    def test_slope_tiles_have_no_edge_markers(self, screen: pygame.Surface) -> None:
        """M2 五轮（官方观感对齐）：脚线/侧缘暗条退役——坡面 tile 无任何逐 tile
        边缘标记（平滑坡面表达高度；丘陵密布图上边缘标记成棋盘噪声，退役钉）。"""
        hx, hy = _distinct_color_tile()
        renderer = Renderer(screen, elevation=_grid({(hx, hy): 2, (hx, hy - 1): 0, (hx + 1, hy): 0}))
        re = renderer._render_elevation((hx, hy))
        top_y = round(hy * TILE_SIZE_PX - re * ELEVATION_STEP_PX + TOP_OFFSET)
        # 顶面北缘 2px（原脚线位置）= 本 tile 纹理色（非亮脚线）
        assert renderer._terrain.get_at((hx * TILE_SIZE_PX + 16, top_y + 1))[:3] == _tinted(
            _tile_color(hx, hy),
            _grad_lift(renderer, (hx, hy), 16, 1),  # M2 六轮：顶点插值渐变
        )
        # 东缘（原侧缘暗条位置）= 本 tile 纹理色（非深色条）
        assert renderer._terrain.get_at((hx * TILE_SIZE_PX + TILE_SIZE_PX - 1, top_y + 16))[:3] == _tinted(
            _tile_color(hx, hy), _grad_lift(renderer, (hx, hy), TILE_SIZE_PX - 1, 16)
        )

    def test_south_cliff_band_drawn_when_south_lower(self, screen: pygame.Surface) -> None:
        """南邻平滑值更低 → 崖壁 = 本 tile 顶面纹理拉伸 + W4 压暗（分数高差，M2 四/五轮语义）。"""
        hx, hy = _distinct_color_tile()
        grid = _grid({(hx, hy): 2})
        renderer = Renderer(screen, elevation=grid)
        e = renderer._render_elevation((hx, hy))  # 1.0
        e_south = renderer._render_elevation((hx, hy + 1))  # 0.25
        band_top = round(hy * TILE_SIZE_PX + TILE_SIZE_PX - e * ELEVATION_STEP_PX + TOP_OFFSET)
        band_surface_y = band_top + 5  # 崖壁条带内
        got = renderer._terrain.get_at((hx * TILE_SIZE_PX + 16, band_surface_y))[:3]
        shade = min(_CLIFF_SHADE_MAX, round(_CLIFF_SHADE_PER_LEVEL * (e - e_south)))
        expected = _cliff_shaded(_tinted(_tile_color(hx, hy), round(_TINT_PER_LEVEL * e)), shade)
        assert got == expected  # 纹理崖壁（M2 五轮：仍保留显著落差的崖壁断言）

    def test_no_band_when_south_same_elevation(self, screen: pygame.Surface) -> None:
        """南邻平滑同高 → 无崖壁：条带区被南邻上移顶面覆盖（颜色 = 南邻纹理×tint×W4 光照）。"""
        hx, hy = _distinct_color_tile()
        grid = _grid({(hx, hy): 2, (hx, hy + 1): 2})
        renderer = Renderer(screen, elevation=grid)
        re_south = renderer._render_elevation((hx, hy + 1))  # 1.25
        band_surface_y = round((hy + 1) * TILE_SIZE_PX - re_south * ELEVATION_STEP_PX + TOP_OFFSET + 5)
        expected_tile = (hx, hy + 1)
        assert renderer._terrain.get_at((hx * TILE_SIZE_PX + 16, band_surface_y))[:3] == _tinted(
            _tile_color(*expected_tile), _grad_lift(renderer, expected_tile, 16, 5)
        )  # M2 六轮：方向光并入顶点插值图（_lit 均匀修正退役）

    def test_no_band_when_south_higher(self, screen: pygame.Surface) -> None:
        """南邻平滑更高 → 无崖壁：残条带被南邻（抬得更高）顶面覆盖。"""
        hx, hy = _distinct_color_tile()
        grid = _grid({(hx, hy): 1, (hx, hy + 1): 3})
        renderer = Renderer(screen, elevation=grid)
        re_south = renderer._render_elevation((hx, hy + 1))  # (12+1)/8
        # 南邻顶面版面区间 [y−re_south×STEP+TOP, +32)：取顶面内中点
        strip_surface_y = round((hy + 1) * TILE_SIZE_PX - re_south * ELEVATION_STEP_PX + TOP_OFFSET + 8)
        expected_tile = (hx, hy + 1)
        assert renderer._terrain.get_at((hx * TILE_SIZE_PX + 16, strip_surface_y))[:3] == _tinted(
            _tile_color(*expected_tile), _grad_lift(renderer, expected_tile, 16, 8)
        )  # M2 六轮：方向光并入顶点插值图

    def test_map_south_edge_counts_as_ground(self, screen: pygame.Surface) -> None:
        """地图南缘（越界平滑值 0/低值）→ 边缘崖壁照画（本 tile 纹理拉伸 + W4 压暗）。"""
        renderer = Renderer(screen, elevation=_grid({(7, MAP_TILES - 1): 2}))
        e = renderer._render_elevation((7, MAP_TILES - 1))
        e_south = renderer._render_elevation((7, MAP_TILES))  # 越界中心 0 → 邻北 2/8 = 0.25
        band_surface_y = round((MAP_TILES - 1) * TILE_SIZE_PX + 32 - e * ELEVATION_STEP_PX + TOP_OFFSET + 5)
        got = renderer._terrain.get_at((7 * TILE_SIZE_PX + 16, band_surface_y))[:3]
        shade = min(_CLIFF_SHADE_MAX, round(_CLIFF_SHADE_PER_LEVEL * (e - e_south)))
        expected = _cliff_shaded(_tinted(_tile_color(7, MAP_TILES - 1), round(_TINT_PER_LEVEL * e)), shade)
        assert got == expected


class TestMechYSortAndOffset:
    def test_y_sort_elevation_weight_first(self, screen: pygame.Surface, monkeypatch: pytest.MonkeyPatch) -> None:
        """排序键 (elevation, y)：低层在前、高层后画（避免高层被低层前景遮挡错序）。"""
        order: list[str] = []
        original = Renderer._draw_unit

        def spy(renderer: Renderer, mech: Mech, cam_x: float, cam_y: float, *, selected: bool) -> None:
            order.append(mech.id)
            original(renderer, mech, cam_x, cam_y, selected=selected)

        monkeypatch.setattr(Renderer, "_draw_unit", spy)
        renderer = Renderer(screen, elevation=_grid({(10, 8): 2}))
        service = BattleService(elevation=renderer._elevation)
        service.add_mech(_mech_at((6, 10), "low-y-large"))  # elev 0, y=336
        service.add_mech(_mech_at((10, 8), "high-elev-small-y"))  # elev 2, y=272
        renderer.render(service, 0, 0)
        assert order == ["low-y-large", "high-elev-small-y"]  # 高层后画（旧纯 y 排序相反）

    def test_same_elevation_keeps_y_order(self, screen: pygame.Surface, monkeypatch: pytest.MonkeyPatch) -> None:
        order: list[str] = []

        def spy(renderer: Renderer, mech: Mech, cam_x: float, cam_y: float, *, selected: bool) -> None:
            order.append(mech.id)

        monkeypatch.setattr(Renderer, "_draw_unit", spy)
        renderer = Renderer(screen, elevation=ElevationGrid.flat())
        service = BattleService()
        service.add_mech(_mech_at((6, 5), "north"))  # y=176
        service.add_mech(_mech_at((6, 8), "south"))  # y=272
        renderer.render(service, 0, 0)
        assert order == ["north", "south"]

    def test_mech_drawn_shifted_up_on_hill(self, screen: pygame.Surface) -> None:
        """机甲按所在 tile 渲染高程同步上移（M2 五轮：平滑 re=1.0 → 上移 16px）。"""
        renderer = Renderer(screen, elevation=_grid({(6, 5): 2}))
        service = BattleService(elevation=renderer._elevation)
        mech = _mech_at((6, 5))
        service.add_mech(mech)
        renderer.render(service, 0, 0)
        mx = int(mech.x)
        body_color = (70, 130, 230)  # PLAYER 阵营色（程序化方块填充）
        shift = round(renderer._render_elevation((6, 5)) * ELEVATION_STEP_PX)
        assert screen.get_at((mx, int(mech.y) - shift))[:3] == body_color
        flat_renderer = Renderer(screen)
        flat_renderer.render(service, 0, 0)
        assert screen.get_at((mx, int(mech.y)))[:3] == body_color  # flat 语义落点在原位


class TestCliTerrainFlag:
    def test_default_flat(self) -> None:
        assert parse_args([]).terrain == "flat"

    def test_hills_flag(self) -> None:
        assert parse_args(["--terrain", "hills"]).terrain == "hills"

    def test_invalid_choice_rejected(self) -> None:
        with pytest.raises(SystemExit):
            parse_args(["--terrain", "bogus"])

    def test_apply_terrain_wiring(self) -> None:
        service = BattleService()
        _apply_terrain(service, "flat", None)
        assert service.elevation.is_flat()
        _apply_terrain(service, "hills", None)
        assert not service.elevation.is_flat()
        explicit = _grid({(3, 4): 1})
        _apply_terrain(service, "hills", explicit)
        assert service.elevation is explicit  # 脚本显式声明优先于 CLI

    def test_apply_terrain_script_override_on_flat(self) -> None:
        service = BattleService()
        explicit = _grid({(3, 4): 1})
        _apply_terrain(service, "flat", explicit)
        assert service.elevation is explicit
