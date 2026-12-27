"""B6 购买屏机甲立绘单测：mech_artwork 候选链精确索引（A 优先 B 兜底）+ None 回退。

官方直源（MechLabScreen.cpp:289-311）：立绘键 = 变体 FileName stem →
MCL_MC_{stem}_{A,B}.tga（CharLower 归一 → 索引小写 stem）。仅精确匹配不走包含链
（防误命中 Selection/组件图）。Surface fixture 自造零入库。"""

from __future__ import annotations

import pygame

from pymc2.infrastructure.mc2_assets import MC2AssetPack


def _pack(tmp_path: object, names: tuple[str, ...]) -> MC2AssetPack:
    """合成 sprite 索引 pack（256×256 自造面——尺寸语义对齐官方立绘）。"""
    pygame.init()
    try:
        sprites = {name: pygame.Surface((256, 256), pygame.SRCALPHA) for name in names}
        return MC2AssetPack(tmp_path, sprites=sprites)  # type: ignore[arg-type]
    finally:
        pygame.quit()


class TestMechArtwork:
    """mech_artwork：候选链精确索引（R12-A 官方口径 px-01→werewolf / ex→urbanmech）。"""

    def test_a_pose_preferred(self, tmp_path: object) -> None:
        """A/B 齐备 → 取 A 姿态（官方 statics 50 待机口径）。"""
        pack = _pack(tmp_path, ("mcl_mc_werewolf_a", "mcl_mc_werewolf_b"))
        artwork = pack.mech_artwork("px-01")
        assert artwork is not None and artwork is pack._sprites["mcl_mc_werewolf_a"]

    def test_b_pose_fallback(self, tmp_path: object) -> None:
        """仅 B → 兜底取 B（缺 A 不回退 None）。"""
        pack = _pack(tmp_path, ("mcl_mc_werewolf_b",))
        artwork = pack.mech_artwork("px-01")
        assert artwork is pack._sprites["mcl_mc_werewolf_b"]

    def test_candidate_chain_suffix_strip(self, tmp_path: object) -> None:
        """hire 产出 px-03+ 剥编号回退 px → madcat；ex → urbanmech。"""
        pack = _pack(tmp_path, ("mcl_mc_madcat_a", "mcl_mc_urbanmech_a"))
        assert pack.mech_artwork("px-04") is pack._sprites["mcl_mc_madcat_a"]
        assert pack.mech_artwork("ex") is pack._sprites["mcl_mc_urbanmech_a"]

    def test_exact_only_no_contains(self, tmp_path: object) -> None:
        """不走包含链：无 _a/_b 精确键 → None（Selection/组件图不误命中）。"""
        pack = _pack(tmp_path, ("mcl_mc_madcat", "mcl_mc_madcatselection"))
        assert pack.mech_artwork("madcatselection") is None
        assert pack.mech_artwork("madcat") is None

    def test_miss_and_empty_return_none(self, tmp_path: object) -> None:
        """未知 kind / 空 kind / 空 pack → None（调用方逐字节回退）。"""
        pack = _pack(tmp_path, ("mcl_mc_madcat_a",))
        assert pack.mech_artwork("nova") is None
        assert pack.mech_artwork("") is None
        assert pack.mech_artwork("   ") is None

    def test_cache_stable_identity(self, tmp_path: object) -> None:
        """重复查询走缓存：同一 Surface 对象（identity 断言）。"""
        pack = _pack(tmp_path, ("mcl_mc_werewolf_a",))
        first = pack.mech_artwork("px-01")
        assert first is not None and first is pack.mech_artwork("px-01")
