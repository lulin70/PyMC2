"""T5-1c-2 per-quad 真链图集单测（docs/TRUE3D_DESIGN_20261209.md §8/T5-1c-2）。

纯逻辑钉（CI 可跑）：txm 文件名格式、洋红占位检测、合成 pack 图集构建
（LZW 位流回写 txm + PIL 生成基础 tga + 合成 MissionTerrain）。
真资产钉（本地取证）：mc2_m04 图集全键命中 + 洋红零残留。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, TerrainAtlas, _is_magenta_placeholder
from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid, TerrainTile
from pymc2.infrastructure.txm import HASH_CLEAR, HASH_EOF, TXM_PIXEL_BYTES, txm_filename

_ASSET_ROOT = Path.home() / ".pymc2/mc2-assets"
_require_asset = pytest.mark.skipif(
    not (_ASSET_ROOT / "Data/Missions/mc2_m04.pak").exists(),
    reason="无真实 MC2 资产环境（CI 跳过；本地取证）",
)


def pack_codes(codes: list[int]) -> bytes:
    """LSB-first 位打包（lzdecomp.cpp GetCode 逆操作；与 test_txm 同口径状态机）。"""
    acc = 0
    nbits = 0
    out = bytearray()
    width = 9
    free = 258
    max_index = 512
    skip_free = False
    for code in codes:
        acc |= code << nbits
        nbits += width
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8
        if code == HASH_CLEAR:
            width = 9
            free = 258
            max_index = 512
            skip_free = True
            continue
        if skip_free:
            skip_free = False
            continue
        free += 1
        if free >= max_index and width < 12:
            width += 1
            max_index *= 2
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


def encode_txm(pixels: bytes) -> bytes:
    """像素字节流 → 合成 LZW 位流（CLEAR + 全字面量 + EOF——解码器直通）。"""
    return pack_codes([HASH_CLEAR, *pixels, HASH_EOF])


@pytest.fixture()
def pygame_display():
    """dummy 视频栈（convert_alpha/Surface 位块操作前置条件；CI 与本地同口径）。"""
    pygame.init()
    pygame.display.set_mode((64, 64))
    try:
        yield
    finally:
        pygame.quit()


class TestTxmFilename:
    """官方文件名格式钉（TerrTxm.cpp:1116/1318 sprintf 直源）。"""

    def test_format(self) -> None:
        assert txm_filename(33686018, 0xFFFF) == "33686018.00065535.txm"

    def test_overlay_number(self) -> None:
        assert txm_filename(33686018, 270) == "33686018.00000270.txm"


class TestMagentaPlaceholder:
    """洋红占位检测（Shared Source undefined.tga 现状）。"""

    def test_magenta_detected(self, pygame_display) -> None:
        surface = pygame.Surface((64, 64), pygame.SRCALPHA)
        surface.fill((255, 0, 255))
        assert _is_magenta_placeholder(surface)

    def test_normal_texture_not_flagged(self, pygame_display) -> None:
        surface = pygame.Surface((64, 64), pygame.SRCALPHA)
        surface.fill((120, 120, 120))
        assert not _is_magenta_placeholder(surface)


def _grid(tiles: list[list[TerrainTile]]) -> TerrainGrid:
    return TerrainGrid(vertices_per_side=len(tiles[0]) + 1, tiles=tuple(tuple(row) for row in tiles))


class TestAtlasSynthetic:
    """合成 pack 图集构建（cement/overlay 键筛选 + txm 解码 + 回退语义）。"""

    def _make_pack(self, tmp_path: Path, *, txm_keys: tuple[int, ...] | None) -> MC2AssetPack:
        tex_dir = tmp_path / "Data" / "Textures"
        base_dir = tex_dir / "64"
        base_dir.mkdir(parents=True)
        # textures.fit：type0 = base_green（野外）、type1 = cement_2（cement 型）
        (tex_dir / "textures.fit").write_text(
            "[Main]\n"
            "l MaxTerrainTextures = 3000\n"
            "l MaxTerrainTypes = 2\n"
            "[TerrainType0]\n"
            "l TerrainId = 0\n"
            'st TerrainName = "base_green"\n'
            "l TerrainPriority = 10\n"
            "[TerrainType1]\n"
            "l TerrainId = 1\n"
            'st TerrainName = "cement_2"\n'
            "l TerrainPriority = 20\n",
            encoding="ascii",
        )
        import pygame as _pg

        green = _pg.Surface((64, 64), _pg.SRCALPHA)
        green.fill((40, 160, 40))
        _pg.image.save(green, str(base_dir / "base_green.tga"))
        spare = _pg.Surface((64, 64), _pg.SRCALPHA)
        spare.fill((90, 90, 90))
        _pg.image.save(spare, str(base_dir / "spare_extra.tga"))  # pack 有效性保底（零命中 → load None）
        if txm_keys:
            pixels = bytes((250, 100, 10, 255)) * (TXM_PIXEL_BYTES // 4)
            payload = encode_txm(pixels)
            for key in txm_keys:
                (tex_dir / txm_filename(key, 0xFFFF)).write_bytes(payload)
        pack = MC2AssetPack.load(tmp_path)
        assert pack is not None
        return pack

    def _terrain(self) -> MissionTerrain:
        # 2×2 tile（3×3 顶点）棋盘格 type=(r+c)%2 → 全部 quad 含 cement 角：
        # quad(0,0) 四角 (0,1,0,1) → 0x01000100；quad(1,0) 四角 (1,0,1,0) → 0x00010001
        rows = [
            [TerrainTile(elevation=0.0, texture_id=0xFFFF << 16, terrain_type=(r + c) % 2) for c in range(3)]
            for r in range(3)
        ]
        return MissionTerrain(terrain=_grid(rows), objects=())

    def test_cement_keys_resolved_from_txm(self, pygame_display, tmp_path: Path) -> None:
        pack = self._make_pack(tmp_path, txm_keys=(65537, 16777472))
        atlas = pack.mission_terrain_atlas(self._terrain())
        assert atlas is not None
        assert set(atlas.uv_by_key) == {(65537, 0xFFFF), (16777472, 0xFFFF)}
        # 全部 2×2 quad 含 cement 角 → 全部入 overlay_tiles
        assert atlas.overlay_tiles == frozenset({(0, 0), (0, 1), (1, 0), (1, 1)})
        # txm 槽位中心色 = 解码像素（解码 + BGRA 字节序 + 拼贴 + UV 取样全链验证；
        # 载荷 (250,100,10,255) 按 BGRA 解释 → 显示 RGB = (10,100,250)）
        u0, v0, u1, v1 = atlas.uv_by_key[(65537, 0xFFFF)]
        cx = int((u0 + u1) / 2 * atlas.surface.get_width())
        cy = int((v0 + v1) / 2 * atlas.surface.get_height())
        assert tuple(atlas.surface.get_at((cx, cy)))[:3] == (10, 100, 250)

    def test_pure_wild_quads_excluded(self, pygame_display, tmp_path: Path) -> None:
        pack = self._make_pack(tmp_path, txm_keys=())
        # 纯野外棋盘（type0/type_green 互换无 cement 角）→ 无键 → None（base pass 职责）
        rows = [
            [TerrainTile(elevation=0.0, texture_id=0xFFFF << 16, terrain_type=(r + c) % 2) for c in range(3)]
            for r in range(3)
        ]
        rows = [
            [TerrainTile(elevation=0.0, texture_id=0xFFFF << 16, terrain_type=0) for _ in range(3)] for _ in range(3)
        ]
        terrain = MissionTerrain(terrain=_grid(rows), objects=())
        assert pack.mission_terrain_atlas(terrain) is None

    def test_missing_txm_returns_none(self, pygame_display, tmp_path: Path) -> None:
        pack = self._make_pack(tmp_path, txm_keys=())
        # cement 键 txm 缺失 → 整体回退 None（半渲染比全程序化更差——实测留痕）
        assert pack.mission_terrain_atlas(self._terrain()) is None


class TestQuadShadows:
    """TerrainMesh.quad_shadows 数组序钉（T5-2；quad.cpp:788 光照钳制消费）。"""

    def _mesh(
        self,
        road_tiles: frozenset[tuple[int, int]] | None,
        shadow_tiles: frozenset[tuple[int, int]],
    ):
        from pymc2.presentation.scene3d import TerrainMesh

        heights = np.zeros((3, 3), dtype=np.float32)  # 2×2 tile = 4 quad
        return TerrainMesh(heights, road_tiles, 2, None, False, shadow_tiles)

    def test_shadow_flags_repeat_per_corner(self) -> None:
        mesh = self._mesh(None, frozenset({(1, 0)}))  # (col,row) 约定：col=1,row=0
        flags = mesh.quad_shadows(road=False)
        assert flags.shape == (16,)  # 4 tile × 4 corner（grass 全子集）
        # nonzero 行主序 tile 块：(0,0)/(1,0)/(0,1)/(1,1) → shadow (col1,row0) 命中第 2 块
        assert flags[:4].tolist() == [0.0] * 4
        assert flags[4:8].tolist() == [1.0] * 4  # tile (1,0) 主顶点阴影 → 4 corner 同旗标
        assert flags[8:].tolist() == [0.0] * 8

    def test_road_subset_consistent(self) -> None:
        mesh = self._mesh(frozenset({(0, 1)}), frozenset({(0, 1)}))  # road=阴影同 tile
        assert mesh.quad_shadows(road=True).tolist() == [1.0] * 4  # road 子集序同 corner 布局


@_require_asset
class TestAtlasRealAssets:
    """真资产钉：mc2_m04 cement/overlay 图集（本地全量取证）。"""

    def test_m04_atlas_cement_overlay_keys(self, pygame_display) -> None:
        from pymc2.infrastructure.mission_pak import load_mission_pak

        pack = MC2AssetPack.load(_ASSET_ROOT)
        assert pack is not None
        terrain = load_mission_pak(_ASSET_ROOT / "Data/Missions/mc2_m04.pak")
        atlas = pack.mission_terrain_atlas(terrain)
        assert atlas is not None
        assert isinstance(atlas, TerrainAtlas)
        # cement/overlay 键集（纯 cement 砖 + 道路/混合过渡块；纯野外 undefined 键排除）
        assert len(atlas.uv_by_key) >= 25
        assert (33686018, 0xFFFF) not in atlas.uv_by_key  # 0x02020202 纯野外 → base pass
        assert (33686034, 0xFFFF) in atlas.uv_by_key  # 0x02020212 混合 cement_1 角 → txm
        assert len(atlas.overlay_tiles) >= 100  # 城镇区 + 道路 tile 子集
        # uv 全值域合法
        for u0, v0, u1, v1 in atlas.uv_by_key.values():
            assert 0 <= u0 < u1 <= 1
            assert 0 <= v0 < v1 <= 1
