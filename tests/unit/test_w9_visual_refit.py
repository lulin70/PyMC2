"""W9 视觉返工单测（D1-D6）：水域波纹/深浅分层/岸线泡沫 + CJK 字体解析单点 +
弹着标记贴地双通道 + Fall 角点枢轴与接地尘土 + 弹坑形态渐变 + minimap 水域。

对应 docs/assets/uat_w9 六项视觉缺陷返工（W9_DESIGN §6 修订留痕延续）：全部走
SDL dummy 确定性渲染断言；程序断言与观感形态同源（e2e 截图为人检证据）。
"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.elevation import MAP_TILES, MutableElevationGrid
from pymc2.domain.entities.mech import FALL_DURATION_S, Faction, Mech, Weapon
from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid, TerrainTile
from pymc2.presentation import briefing as briefing_module
from pymc2.presentation.fonts import (
    _renders_distinct_glyphs,
    _resolve_cjk_font_path,
    ascii_fallback_text,
    load_ui_font,
)
from pymc2.presentation.particles import FADE_MARKER_SIZE_PX, GROUND_PARTICLE_KINDS, FXDirector
from pymc2.presentation.renderer import (
    _CLIFF_SHADE_MAX,
    _CLIFF_SHADE_PER_LEVEL,
    _FOREST_CROWN_DARK,
    _FOREST_CROWN_LIGHT,
    _FOREST_HIGHLIGHT,
    _TINT_PER_LEVEL,
    _WATER_FOAM_COLOR,
    ELEVATION_STEP_PX,
    Renderer,
    _tile_color,
)
from pymc2.presentation.tactical_hud import _MINIMAP_FOREST, MINIMAP_SIZE_PX, bake_minimap
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (1280, 720)
_PLAYER_BLUE = (70, 130, 230)


@pytest.fixture()
def screen() -> pytest.Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def _water_renderer(screen: pygame.Surface) -> Renderer:
    """行 0-2 水域旗标合成 pak 渲染器（E2/I5 同款构局）。"""
    tiles = tuple(
        tuple(TerrainTile(elevation=0.0, texture_id=None, terrain_type=None, water=row < 3) for _ in range(40))
        for row in range(40)
    )
    terrain = MissionTerrain(terrain=TerrainGrid(vertices_per_side=41, tiles=tiles), objects=())
    return Renderer(screen, mission_terrain=terrain)


class TestD1WaterRipple:
    """D1 水域：正弦相位波纹（帧间幅度阈值）+ 深浅两档半透明 + 岸线泡沫。"""

    def test_frames_peak_diff_at_least_30(self, screen: pygame.Surface) -> None:
        """帧 0 vs 帧 2（相位差半周期）：探针 tile 区域最大通道差 ≥30（D1 阈值）。"""
        renderer = _water_renderer(screen)
        renderer.advance_animation(0.0)
        renderer.render(BattleService(), 0.0, 0.0)
        frame0 = [screen.get_at((x, y))[:3] for x in range(164, 188, 2) for y in range(40, 56, 2)]
        renderer.advance_animation(500.0)  # 帧 2（相位差 π）
        renderer.render(BattleService(), 0.0, 0.0)
        frame2 = [screen.get_at((x, y))[:3] for x in range(164, 188, 2) for y in range(40, 56, 2)]
        peak = max(max(abs(a - b) for a, b in zip(p0, p2, strict=True)) for p0, p2 in zip(frame0, frame2, strict=True))
        assert peak >= 30

    def test_depth_tiers_semitransparent(self, screen: pygame.Surface) -> None:
        """深浅两档可辨（邻陆=浅水亮、离岸=深水暗）且均半透明（透出地形非实心板）。"""
        renderer = _water_renderer(screen)
        renderer.advance_animation(0.0)
        renderer.render(BattleService(), 0.0, 0.0)
        deep = screen.get_at((176, 16))[:3]  # tile (5,0)：4 邻全水域 → 深水
        shallow = screen.get_at((176, 80))[:3]  # tile (5,2)：南邻陆地 → 浅水
        assert deep != shallow  # 两档分层可辨
        plain = Renderer(screen)  # 无水域对照：同位 = 地形原色
        plain.render(BattleService(), 0.0, 0.0)
        ground = plain.screen.get_at((176, 16))[:3]
        assert deep != ground and shallow != ground  # 半透明叠加（非整块纯色替换）
        # 叠加结果向水色收敛但保留地形成分（alpha ∈ (0, 255) 的混合特征）
        assert deep[2] > ground[2] and deep[0] > ground[0] - 40  # 蓝主导抬升

    def test_shore_foam_strip(self, screen: pygame.Surface) -> None:
        """岸线泡沫：贴岸 tile 陆侧边出现浅色泡沫条（消直角硬边）；泡沫面元与
        渲染合成同色系。"""
        renderer = _water_renderer(screen)
        strip = renderer._water_foam_strip(2)  # 南缘泡沫面元（南缘 = 贴岸边）
        assert strip.get_at((16, 30))[:3] == _WATER_FOAM_COLOR
        renderer.advance_animation(0.0)
        renderer.render(BattleService(), 0.0, 0.0)
        # tile (5,2) 南缘（世界 y≈93-95）：泡沫/水合成像素显著亮于深水基色
        edge_pixels = [screen.get_at((x, y))[:3] for x in range(164, 188, 2) for y in range(92, 96)]
        assert any(pixel[0] > 140 and pixel[2] > 170 for pixel in edge_pixels)


class TestD2CjkFontSinglePoint:
    """D2 字体解析单点：CJK 命中渲染真实字形；无 CJK 环境回退 + ASCII 化。"""

    def test_font_resolution_and_glyph_check(self) -> None:
        font, has_cjk = load_ui_font(18)
        resolved = _resolve_cjk_font_path()
        assert has_cjk == (resolved is not None)  # 探测结论与字形校验一致
        if font is None:
            pytest.skip("无字体环境（CI 打包镜像）：回退路径由降级断言覆盖")
        if resolved is None:
            assert has_cjk is False  # 无 CJK 环境：回退 pygame 默认字体不炸
        else:
            assert has_cjk is True
            # 双字像素差（与解析单点同式合成校验）：命中字体渲染真实 CJK 字形（非豆腐块）
            assert _renders_distinct_glyphs(font)

    def test_ascii_fallback_and_title_line(self) -> None:
        assert ascii_fallback_text("渡河突破口-m1") == "-m1"  # 中文段剔除、ASCII 保留
        data = briefing_module.BriefingData("m1", "渡河突破口", None, (), (), 0)
        assert "渡河突破口" in briefing_module._title_line(data, True)  # CJK 命中：原样
        plain = briefing_module._title_line(data, False)  # 无 CJK：任务名 ASCII 化
        assert all(ord(ch) < 128 for ch in plain)
        assert plain == "MISSION BRIEFING: m1"


class TestD3FadeMarkerGroundPass:
    """D3 弹着标记：贴地双通道（地面印记画单位层之下；空气通道不再重复绘制）。"""

    def test_ground_channel_draws_air_channel_skips(self, screen: pygame.Surface) -> None:
        renderer = Renderer(screen)
        renderer.render(BattleService(), 0.0, 0.0)
        baseline = pygame.image.tobytes(screen, "RGB")
        fx = FXDirector()
        fx.pool.spawn("fade_marker", 640.0, 360.0, 0.0, 0.0, 0.2, FADE_MARKER_SIZE_PX)
        renderer.set_particle_layer(fx)
        fx.draw(renderer)  # 空气通道：跳过贴地 kind → 输出不变
        assert pygame.image.tobytes(screen, "RGB") == baseline
        fx.draw_ground(renderer)  # 贴地通道：实心圆印记（满寿命 alpha=255 原色）
        assert screen.get_at((640, 360))[:3] == (96, 56, 34)  # 暗橙棕弹着焦痕
        assert pygame.image.tobytes(screen, "RGB") != baseline

    def test_fade_marker_in_ground_kind_set(self) -> None:
        assert frozenset({"fade_marker"}) == GROUND_PARTICLE_KINDS


class TestD4FallPivotAndDust:
    """D4 Fall：程序化路径绕底部角点倾倒（站位中心腾空可辨）+ 接地尘土一发。"""

    def test_pivot_rotation_clears_standing_center(self, screen: pygame.Surface) -> None:
        service = BattleService()
        mech = Mech("px-01", Faction.PLAYER, 300.0, 300.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
        mech.take_damage(10_000)
        mech.begin_fall()
        mech.fall_elapsed_s = FALL_DURATION_S * 0.9
        service.add_mech(mech)
        renderer = Renderer(screen)
        renderer.fall_enabled = True
        fx = FXDirector()
        renderer.set_particle_layer(fx)
        renderer.render(service, 0.0, 0.0)
        assert screen.get_at((300, 300))[:3] != _PLAYER_BLUE  # 站位中心已空（倾倒可辨）
        assert fx.pool.count_kind("dust") == 6  # 接地尘土簇（进度 ≥0.85 触发）
        renderer.render(service, 0.0, 0.0)
        assert fx.pool.count_kind("dust") == 6  # 同次倒地只发一发（留痕去重）

    def test_fall_close_resets_dust_mark(self, screen: pygame.Surface) -> None:
        service = BattleService()
        mech = Mech("px-01", Faction.PLAYER, 300.0, 300.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
        mech.take_damage(10_000)
        mech.begin_fall()
        mech.fall_elapsed_s = FALL_DURATION_S  # 收口瞬间（fall_progress → None）
        service.add_mech(mech)
        renderer = Renderer(screen)
        renderer.fall_enabled = True
        renderer.set_particle_layer(FXDirector())
        renderer.render(service, 0.0, 0.0)
        mech.tick(FALL_DURATION_S)  # 收口 → falling=False（尘土留痕复位）
        renderer.render(service, 0.0, 0.0)  # 收口后首帧：留痕复位
        assert renderer._fall_dust_done == set()


class TestD5CraterShape:
    """D5 弹坑形态：径向色阶（中心深→边缘浅）+ 坑缘描边 + 崖壁渐变底边。"""

    def test_crater_radial_gradient_and_rim(self, screen: pygame.Surface) -> None:
        rows = [[2] * MAP_TILES for _ in range(MAP_TILES)]
        grid = MutableElevationGrid(rows)
        assert grid.crater((12, 12)) == 9
        service = BattleService(elevation=grid)
        service.add_mech(Mech("px-01", Faction.PLAYER, 208.0, 336.0, weapon=Weapon("ppc", 25, 420.0, 2.0)))
        renderer = Renderer(screen, elevation=grid)
        renderer.render(service, 0.0, 0.0)

        def face_sum(tile: tuple[int, int]) -> int:
            re = renderer._render_elevation(tile)
            y = round(tile[1] * 32 - re * ELEVATION_STEP_PX + 48) + 8
            return sum(screen.get_at((tile[0] * 32 + 16, y))[:3])

        center = face_sum((12, 12))  # 弹坑中心：3 档色阶最深档
        ring = face_sum((13, 13))  # 坑缘对角 tile：最浅档
        assert center < ring  # 中心深色 → 边缘渐变到地形色
        # 坑缘描边：北缘贴陆 tile (12,11) 顶部 2px 深于面心
        re = renderer._render_elevation((12, 11))
        face_y = round(11 * 32 - re * ELEVATION_STEP_PX + 48)
        rim = sum(screen.get_at((12 * 32 + 16, face_y))[:3])
        assert rim < face_sum((12, 11))

    def test_cliff_band_gradient_bottom_fades(self, screen: pygame.Surface) -> None:
        """崖壁条带：上段全量阴影（P1-A 钉口径）、底行渐变趋 0（消近黑矩形）。"""
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        rows[5][7] = 2  # 单丘：平滑 e=1.0 / 南邻 0.25 → band_h=12, shade=min(110, 34)
        renderer = Renderer(screen, elevation=MutableElevationGrid(rows))
        e = renderer._render_elevation((7, 5))
        e_south = renderer._render_elevation((7, 6))
        shade = min(_CLIFF_SHADE_MAX, round(_CLIFF_SHADE_PER_LEVEL * (e - e_south)))
        base = tuple(min(255, c + round(_TINT_PER_LEVEL * e)) for c in _tile_color(7, 5))
        band_top = round(5 * 32 + 32 - e * ELEVATION_STEP_PX + 48)
        top_pixel = renderer._terrain.get_at((7 * 32 + 16, band_top))[:3]
        bottom_pixel = renderer._terrain.get_at((7 * 32 + 16, band_top + 11))[:3]
        expected_top = tuple(max(0, c - shade) for c in base)
        assert top_pixel == expected_top  # 上段全量阴影（存量钉同式）
        assert sum(bottom_pixel) > sum(top_pixel)  # 底行渐变回纹理色（非整条近黑）


class TestD6MinimapWater:
    """D6 minimap 水域：bake_minimap 水色 tile + renderer 底图注入路径。"""

    def test_bake_minimap_paints_water_tiles(self) -> None:
        terrain = pygame.Surface((1280, 1280))
        terrain.fill((60, 100, 50))
        plain = bake_minimap(terrain)
        painted = bake_minimap(terrain, water_tiles=frozenset({(3, 1), (4, 1)}))
        assert plain.get_size() == (MINIMAP_SIZE_PX, MINIMAP_SIZE_PX)
        assert painted.get_at((17, 7))[:3] == (44, 84, 150)  # tile (3,1) 水色
        assert painted.get_at((30, 30))[:3] != (44, 84, 150)  # 非水域 tile 不受影响
        assert plain.get_at((17, 7))[:3] != (44, 84, 150)  # 未注入 = 存量输出

    def test_renderer_minimap_base_carries_water(self, screen: pygame.Surface) -> None:
        renderer = _water_renderer(screen)
        base = renderer.minimap_base
        assert base is not None
        assert base.get_at((26, 8))[:3] == (44, 84, 150)  # 行 0-2 水域 → 缩略图水色
        assert base.get_at((26, 20))[:3] != (44, 84, 150)  # 行 3+ 陆地不变

    def test_set_water_tiles_rebakes(self, screen: pygame.Surface) -> None:
        renderer = Renderer(screen)
        assert renderer.minimap_base is not None
        assert renderer.minimap_base.get_at((26, 8))[:3] != (44, 84, 150)
        renderer.set_water_tiles(frozenset({(5, y) for y in range(3)}))
        assert renderer._water_tiles == frozenset({(5, 0), (5, 1), (5, 2)})
        assert renderer.minimap_base.get_at((28, 8))[:3] == (44, 84, 150)  # tile (5,1) 列


class TestForestCanopy:
    """森林视觉（W9 目检返工缺陷 1）：程序化树丛确定性 + top/iso 双投影 + minimap。

    2.22 森林 tile 视觉留痕（用户可感知 ×0.8 掩护）：判定源 = set_forest_tiles 注入
    集合（BattleService.forest_tiles 同源）；空集 = 渲染输出与存量逐字节不变。"""

    def test_tile_surface_deterministic_and_colored(self, screen: pygame.Surface) -> None:
        """同 tile 恒同形（md5 tile 哈希缓存）；异 tile 异形；深绿圆冠 + 浅绿高光齐备。"""
        renderer = Renderer(screen)
        first = renderer._forest_tile_surface((7, 10))
        assert renderer._forest_tile_surface((7, 10)) is first  # 同 tile 缓存命中恒同形
        other = renderer._forest_tile_surface((8, 10))
        assert pygame.image.tobytes(other, "RGBA") != pygame.image.tobytes(first, "RGBA")
        colors = [first.get_at((x, y))[:3] for x in range(32) for y in range(32)]
        crowns = sum(1 for c in colors if c in (_FOREST_CROWN_DARK, _FOREST_CROWN_LIGHT))
        highlights = sum(1 for c in colors if c == _FOREST_HIGHLIGHT)
        assert crowns > 0 and highlights > 0  # 2-3 冠（双色档）+ 西北角浅绿高光

    def test_top_projection_canopy_pixels_and_empty_noop(self, screen: pygame.Surface) -> None:
        """top：森林 tile 冠层深绿像素可辨（暗于草地基色）；空集 = 存量输出逐字节不变。"""
        service = BattleService()
        renderer = Renderer(screen)
        renderer.render(service, 0.0, 0.0)
        baseline = pygame.image.tobytes(screen, "RGB")
        renderer.set_forest_tiles(frozenset({(7, 10), (8, 10), (7, 8)}))
        renderer.render(service, 0.0, 0.0)
        canopy = [screen.get_at((7 * 32 + x, 8 * 32 + y))[:3] for x in range(0, 32, 2) for y in range(0, 32, 2)]
        assert any(sum(c) < 150 and c[1] > c[0] and c[1] > c[2] for c in canopy)  # 冠层可辨
        plain = Renderer(screen)
        plain.render(service, 0.0, 0.0)
        assert pygame.image.tobytes(screen, "RGB") == baseline  # 空集零改动（回归钉口径）

    def test_iso_projection_footprint_follows_terrain(self, screen: pygame.Surface) -> None:
        """iso：树丛贴片随地形条带透视（横向 ×scale + 纵向足迹投影，水域先例）——
        冠层像素落在投影足迹内；注入前后全屏字节差可辨。"""
        service = BattleService()
        renderer = Renderer(screen, projection="isometric")
        renderer.render(service, 0.0, 0.0)
        baseline = pygame.image.tobytes(screen, "RGB")
        renderer.set_forest_tiles(frozenset({(20, 10)}))
        renderer.render(service, 0.0, 0.0)
        center_x, center_y = renderer.world_to_screen(20 * 32 + 16, 10 * 32 + 16, 0.0, 0.0)
        footprint = [
            screen.get_at((center_x + dx, center_y + dy))[:3] for dx in range(-70, 71, 4) for dy in range(-32, 33, 4)
        ]
        assert any(sum(c) < 150 and c[1] > c[0] and c[1] > c[2] for c in footprint)  # 足迹内冠层可辨
        assert pygame.image.tobytes(screen, "RGB") != baseline  # 注入即变化（iso 路径生效）

    def test_minimap_forest_overlay_and_setter_rebakes(self, screen: pygame.Surface) -> None:
        """minimap：森林 tile 淡绿叠加（bake_minimap water_tiles 先例）；set_forest_tiles
        重烘焙底图同步；未注入 = 存量输出。"""
        renderer = Renderer(screen)
        assert renderer.minimap_base is not None
        step = MINIMAP_SIZE_PX / MAP_TILES
        probe = (round(7 * step) + 1, round(10 * step) + 1)  # tile (7,10) 缩略图内点
        assert renderer.minimap_base.get_at(probe)[:3] != _MINIMAP_FOREST
        renderer.set_forest_tiles(frozenset({(7, 10)}))
        assert renderer._forest_tiles == frozenset({(7, 10)})
        assert renderer.minimap_base.get_at(probe)[:3] == _MINIMAP_FOREST  # 淡绿叠加同步
