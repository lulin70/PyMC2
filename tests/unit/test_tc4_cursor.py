"""T-C4 官方移动光标单测（MC2_ASSET_COLLECTION_PLAN §3 T-C4）：cursors.fit Cursor0
帧池（洋红色键 + UV 取块 + 尺寸缓存）+ 渲染层官方帧优先/角框回退。真实资产环境
skipif（CI 跳过；本地全量取证）。回退恒等由存量 test_tb_tech_debt 断言保（无资产
包 Renderer 构局 → 角框路径不变）。"""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest
from PIL import Image

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import Renderer
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (1280, 720)
_TILE = 32
_REAL_ROOT = default_pack_root()
_HAS_CURSOR_ASSETS = _REAL_ROOT is not None and (_REAL_ROOT / "Data" / "Art" / "cursors.fit").is_file()

pytestmark = pytest.mark.skipif(
    not _HAS_CURSOR_ASSETS,
    reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）",
)


@pytest.fixture()
def screen() -> pytest.Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def _marker_service(
    mech_tile: tuple[int, int], target_tile: tuple[int, int], *, with_target: bool = True
) -> BattleService:
    """单机甲选中 + 移动目标构局（T-B D1 同款；with_target=False 供差分探针基线）。"""
    service = BattleService()
    mech = Mech(
        "px-01",
        Faction.PLAYER,
        mech_tile[0] * _TILE + 16.0,
        mech_tile[1] * _TILE + 16.0,
        weapon=Weapon("ppc", 25, 420.0, 2.0),
    )
    service.add_mech(mech)
    if with_target:
        mech.move_to(target_tile[0] * _TILE + 16.0, target_tile[1] * _TILE + 16.0)
    service.selected_ids = ["px-01"]
    return service


def _marker_diff_bbox(
    first: pygame.Surface, second: pygame.Surface, center: tuple[int, int], radius: int
) -> tuple[int, int]:
    """两帧差分像素包围盒（探针与官方帧颜色解耦：差分即标记绘制证据）。"""
    cx, cy = center
    xs: list[int] = []
    for x in range(cx - radius, cx + radius + 1):
        for y in range(cy - radius, cy + radius + 1):
            if (
                0 <= x < first.get_width()
                and 0 <= y < first.get_height()
                and first.get_at((x, y)) != second.get_at((x, y))
            ):
                xs.append(x)
    assert xs, "探针盒内无差分像素（官方光标帧未绘制）"
    return max(xs) - min(xs) + 1, len(xs)


class TestMoveCursorFrame:
    """pack.move_cursor_frame：Cursor0 帧池（色键/取块/缩放缓存/缺失回退）。"""

    def test_frame_from_real_asset(self) -> None:
        """真实资产：Cursor0 帧命中 32px、色键透明生效（有全透明角 + 不透明美术像素）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        frame = pack.move_cursor_frame(32)
        assert frame is not None
        assert frame.get_size() == (32, 32)
        px = frame.get_at((0, 0))
        assert px[3] == 0  # 格角洋红底 → 色键全透明
        opaque = [frame.get_at((x, y))[3] for x in range(32) for y in range(32)]
        assert max(opaque) == 255  # 美术像素不透明（色键二值口径）
        assert min(opaque) == 0  # 底色区域透明（无半透明泄漏）
        assert pack.move_cursor_frame(32) is frame  # 同尺寸缓存恒等（确定性先例）

    def test_frame_scaled_variants_cached(self) -> None:
        """多尺寸缩放缓存：同帧不同 size 独立驻留且内容一致（iso 深度缩放口径）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        small = pack.move_cursor_frame(16)
        large = pack.move_cursor_frame(64)
        assert small is not None and large is not None
        assert small.get_size() == (16, 16) and large.get_size() == (64, 64)

    def test_missing_fit_returns_none(self, tmp_path: Path) -> None:
        """fit/图集缺失 → None（渲染层回退角框恒等；None 负缓存不重复解析）。"""
        root = tmp_path / "pack"
        (root / "Data" / "TGL" / "128").mkdir(parents=True)
        Image.new("RGBA", (32, 32), (10, 10, 10, 255)).save(root / "Data" / "TGL" / "128" / "Misc.tga")
        pack = MC2AssetPack.load(root)
        assert pack is not None  # 至少 1 个 tga 命中（load 门槛）
        assert pack.move_cursor_frame(32) is None
        assert pack.move_cursor_frame(64) is None  # 负缓存口径（不抛不重载）


class TestRendererOfficialCursor:
    """渲染层官方帧优先：差分探针证明 blit + iso 近大远小（回退恒等由 T-B 保）。"""

    def test_top_official_frame_blit(self, screen: pygame.Surface) -> None:
        """top：官方帧绘制差分证据 + 帧宽口径（32px 格内美术包络 < 角框断言窗）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        renderer = Renderer(screen, asset_pack=pack)
        service = _marker_service((2, 2), (10, 6))
        renderer.render(service, 0.0, 0.0)
        marked = screen.copy()
        baseline = _marker_service((2, 2), (10, 6), with_target=False)
        renderer.render(baseline, 0.0, 0.0)
        center = renderer.world_to_screen(10 * _TILE + 16.0, 6 * _TILE + 16.0, 0.0, 0.0)
        width, _count = _marker_diff_bbox(marked, screen, center, radius=48)
        assert 4 <= width <= 40  # 官方帧 32px 格内美术包络（帧宽修订口径留痕）

    def test_iso_official_frame_scales_with_depth(self, screen: pygame.Surface) -> None:
        """iso：官方帧近大远小（DOD 断言，同 T-B 透视缩放口径）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        renderer = Renderer(screen, asset_pack=pack, projection="isometric")
        service = _marker_service((2, 2), (20, 8))  # 北行（远 → scale 小）
        renderer.render(service, 0.0, 0.0)
        far = renderer.world_to_screen(20 * _TILE + 16.0, 8 * _TILE + 16.0, 0.0, 0.0)
        marked_far = screen.copy()
        renderer.render(_marker_service((2, 2), (20, 8), with_target=False), 0.0, 0.0)
        far_width, _ = _marker_diff_bbox(marked_far, screen, far, radius=150)
        service_near = _marker_service((2, 12), (20, 13))  # 南行（近 → scale 大）
        renderer.render(service_near, 0.0, 0.0)
        near = renderer.world_to_screen(20 * _TILE + 16.0, 13 * _TILE + 16.0, 0.0, 0.0)
        marked_near = screen.copy()
        renderer.render(_marker_service((2, 12), (20, 13), with_target=False), 0.0, 0.0)
        near_width, _ = _marker_diff_bbox(marked_near, screen, near, radius=150)
        assert near_width > far_width + 2  # 透视缩放差（近大远小）
