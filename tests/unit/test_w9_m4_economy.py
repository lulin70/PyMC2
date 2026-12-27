"""W9 M4 随机与经济单测（W9_TEST_PLAN §2.3：U17-U23，7 例）。

2.19 战利品掉落（RNG 注入强制/白名单/库存序列化）+ 2.22 森林遮挡（×0.8 十采样
/空集回退/pak 枚举优先）+ U23 战役链三连（mission_chain 现有功能程序化，FR-C4 口径）
+ U22 C-Bills 展示映射（2.32 批 C：单点常量/存储键零迁移，测试计划 §2.3 表映射）。
"""

from __future__ import annotations

import ast
import random
from pathlib import Path

import pytest

import pymc2.services.loot_service as loot_module
from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, Mech, Weapon
from pymc2.domain.entities.mech_chassis import MechLocation
from pymc2.domain.systems.ballistic import resolve_shot
from pymc2.domain.terrain_rules import (
    FOREST_COVER_MULTIPLIER,
    forest_tiles_from_grid,
    is_forest_tile,
)
from pymc2.infrastructure.mission_pak import TerrainGrid, TerrainTile
from pymc2.main import _settlement_overlay
from pymc2.presentation.briefing import build_briefing_data
from pymc2.presentation.renderer import currency_slot_text
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import C_BILLS, CampaignState, start_campaign
from pymc2.services.loot_service import LOOT_DROP_CHANCE, LootService
from pymc2.services.mission_chain import MissionChain, MissionResult


def _tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2)


class _FixedRng:
    """固定随机源：random() 恒 value / uniform(a,b) 恒中点（确定性单发判定）。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def _loot_roster(service: BattleService, count: int) -> None:
    """满编敌方名册（逐台双挂载武器——底盘可配武器表 = mlaser/ppc）。"""
    for index in range(count):
        mech = Mech(
            f"ex-{index:02d}",
            Faction.ENEMY,
            100.0 + index * 40.0,
            320.0,
            weapon=Weapon("mlaser", 15, 360.0, 2.5),
        )
        mech.chassis.mount_weapon(Weapon("ppc", 25, 420.0, 2.0))
        service.add_mech(mech)


class TestLootProbability:
    def test_u17_loot_20_kills_six_plus_minus_two_and_reproducible(self) -> None:
        """U17：RNG 注入 20 次击毁 → 6±2 掉落（DOD）；同 seed 确定性可复现。"""

        def sample(seed: int) -> int:
            rng = random.Random(seed)
            service = BattleService(rng=rng)
            _loot_roster(service, 20)
            loot = LootService(rng)
            drops = 0
            for index in range(20):
                mech = service.get(f"ex-{index:02d}")
                assert mech is not None
                if loot.roll_drop(rng, mech) is not None:
                    drops += 1
            return drops

        assert LOOT_DROP_CHANCE == 0.3
        total = sample(2026)
        assert 4 <= total <= 8  # DOD 6±2（30% × 20）
        assert total == sample(2026)  # 确定性可复现（同 seed 同随机序列）


class TestLootWhitelist:
    def test_u18_drop_in_chassis_pool_and_inventory_serialization(self) -> None:
        """U18：掉落武器 ∈ chassis 池；collect 入 campaign 库存；序列化缺键默认空表。"""
        rng = random.Random(7)
        service = BattleService(rng=rng)
        _loot_roster(service, 1)
        mech = service.get("ex-00")
        assert mech is not None
        pool = {weapon.name for weapon in mech.weapons}
        assert pool == {"mlaser", "ppc"}
        loot_service = LootService(rng)
        seen: set[str] = set()
        for _ in range(60):
            loot = loot_service.roll_drop(rng, mech)
            if loot is not None:
                assert loot.item_id in pool  # 白名单：恒为底盘挂载武器之一
                assert loot.source_unit_id == "ex-00"
                seen.add(loot.item_id)
        assert seen  # 60 次采样（p=0.3）至少一次掉落
        # collect：已摧毁敌机逐台判定入库存
        state = CampaignState(campaign_id="t")
        for unit in service.mechs.values():
            unit.take_damage(10_000)
        collected = loot_service.collect(state, service)
        assert len(collected) == 1 and collected[0] in pool
        assert state.inventory == collected
        # 序列化往返 + 旧档缺键默认空表（W8 先例）
        data = state.to_dict()
        assert data["inventory"] == collected
        assert CampaignState.from_dict(data).inventory == collected
        legacy = CampaignState.from_dict({key: value for key, value in data.items() if key != "inventory"})
        assert legacy.inventory == []


class TestRngInjectionEnforced:
    def test_u19_loot_service_requires_rng_and_module_has_no_random(self) -> None:
        """U19（评审条件）：LootService 无 rng 构造 → 报错；模块零 random 引用。"""
        with pytest.raises(TypeError):
            LootService()  # 缺参即报错（构造强制注入）
        with pytest.raises(ValueError):
            LootService(None)  # type: ignore[arg-type]  # 显式 None 同样拒绝
        # 静态断言：loot_service 模块零 random 导入（ast 解析，非文本匹配）
        source = Path(loot_module.__file__).read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                assert all(alias.name != "random" for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "random"


class TestForestCover:
    def test_u20_forest_hit_multiplier_ten_samples_los_movement_unchanged(self) -> None:
        """U20：森林 tile 内被击命中率 ×0.8（10 采样验证）；LOS/移动不变。"""
        attacker = Mech("px-01", Faction.PLAYER, 0.0, 0.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
        target = Mech("ex-01", Faction.ENEMY, 0.0, 0.0, weapon=Weapon("mlaser", 15, 360.0, 2.5))
        samples = [round(0.05 + 0.1 * index, 2) for index in range(10)]  # 0.05..0.95 十采样
        plain_hits = sum(resolve_shot(attacker, target, _FixedRng(value)).hit for value in samples)
        forest_hits = sum(
            resolve_shot(attacker, target, _FixedRng(value), cover_multiplier=FOREST_COVER_MULTIPLIER).hit
            for value in samples
        )
        assert plain_hits == 10  # 贴脸基准命中 100%（p=1.0）
        assert forest_hits == 8  # ×0.8 → 阈值 0.8：10 采样 8 中（-20% 相对降幅 DOD）
        # 战斗层接线：target 在森林集 → fire_at 命中判定走 ×0.8 分支
        # （rng 0.79：普通路径必中 <1.0；森林路径必失 ≥0.8——单发确定性对照）
        service = BattleService(rng=_FixedRng(0.79), forest_tiles=frozenset({(7, 10)}))
        service.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center((6, 10)), weapon=Weapon("ppc", 25, 420.0, 2.0)))
        service.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center((7, 10)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
        assert service.fire_at("px-01", "ex-01") is True
        projectile = service.projectiles[0]
        assert projectile.will_hit is False  # ×0.8 后 0.79 ≥ 0.8 → 未命中
        # LOS 不变：森林集不参与视线判定（flat 快路径恒通）
        assert service.elevation.has_line_of_sight((6, 10), (7, 10)) is True
        # 移动不变：森林集合不阻挡移动指令
        assert service.move_mech("px-01", *_tile_center((6, 8))) is True

    def test_u21_forest_empty_set_fallback_identity_and_pak_priority(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """U21：无 pak → 空集零改动（存量路径恒等）；pak terrain_type 枚举优先。"""
        # 回退规则明示：无 terrain_type → False；有值但官方枚举集未逆明（空）→ False
        assert is_forest_tile((5, 5)) is False
        assert is_forest_tile((5, 5), terrain_type=9) is False
        tiles = tuple(
            tuple(TerrainTile(elevation=0.0, texture_id=None, terrain_type=None) for _ in range(4)) for _ in range(4)
        )
        assert forest_tiles_from_grid(TerrainGrid(vertices_per_side=5, tiles=tiles)) == frozenset()

        # 战局恒等：forest_tiles 缺省与注入空集——同 rng 序列同结果（存量零改动）
        def shoot(forest: frozenset[tuple[int, int]] | None) -> tuple[bool, float, float]:
            service = BattleService(rng=random.Random(11), forest_tiles=forest)
            service.add_mech(
                Mech("px-01", Faction.PLAYER, *_tile_center((6, 10)), weapon=Weapon("ppc", 25, 420.0, 2.0))
            )
            service.add_mech(
                Mech("ex-01", Faction.ENEMY, *_tile_center((9, 10)), weapon=Weapon("mlaser", 15, 360.0, 2.5))
            )
            assert service.fire_at("px-01", "ex-01") is True
            projectile = service.projectiles[0]
            return (projectile.will_hit, projectile.impact_x, projectile.impact_y)

        assert shoot(None) == shoot(frozenset())
        # pak 枚举优先（逆向补 FOREST_TERRAIN_TYPES 常量即全链生效的路径）
        import pymc2.domain.terrain_rules as terrain_rules

        monkeypatch.setattr(terrain_rules, "FOREST_TERRAIN_TYPES", frozenset({3}))
        assert is_forest_tile((5, 5), terrain_type=3) is True
        mixed = tuple(
            tuple(
                TerrainTile(elevation=0.0, texture_id=None, terrain_type=3 if (row + col) % 2 == 0 else None)
                for col in range(4)
            )
            for row in range(4)
        )
        forest = forest_tiles_from_grid(TerrainGrid(vertices_per_side=5, tiles=mixed))
        assert (0, 0) in forest and (1, 1) in forest  # 命中枚举 → 判森林
        assert (1, 0) not in forest and (0, 1) not in forest  # 未命中 → 不判（不回退）


class TestMissionChainThreeMissions:
    def test_u23_mission_chain_serial_settlement_and_carryover(self) -> None:
        """U23：mission_chain 三任务串行结算/名册携带正确（FR-C4 口径，现有功能程序化）。"""
        state = start_campaign()
        chain = MissionChain()
        assert tuple(mission.mission_id for mission in chain.missions) == (
            "m1_river_crossing",
            "m2_ridge_ambush",
            "m3_final_assault",
        )
        for index in range(3):
            mission = chain.missions[index]
            battle = chain.start_mission(state, rng=random.Random(index))
            assert len(battle.mechs) == len(state.roster) + len(mission.enemies)
            for unit in list(battle.mechs.values()):
                if unit.faction is Faction.ENEMY:
                    unit.take_damage(10_000)  # 敌全灭 → 胜利结算
            result = chain.complete_mission(state, battle)
            assert result.victory is True
            assert result.mission_id == mission.mission_id
            assert state.mission_index == index + 1  # 指针串行推进
        assert not chain.has_next(state)
        assert len(state.roster) == 3  # 幸存者携带回写（零损失名册原样——R12-A 官方 3 台）


class TestSettlementLootCentralization:
    """D7 结算入账服务化：salvage+reward+loot 集中 complete_mission 单一入口（勿散在
    视图/测试层）；rng 沿 LootService 强制注入口径，缺省 None 不收（存量调用零改动）。"""

    def _cleared_battle(self, state: CampaignState) -> BattleService:
        """m1 编制 + 敌全灭战局（结算输入；CT 打穿全毁，残骸有余量 → salvage > 0）。"""
        battle = MissionChain().start_mission(state, rng=random.Random(1))
        for unit in list(battle.mechs.values()):
            if unit.faction is Faction.ENEMY:
                unit.apply_damage(MechLocation.CT, 27.0)
        return battle

    def test_complete_mission_with_rng_collects_loot_into_result_and_inventory(self) -> None:
        state = start_campaign()
        battle = self._cleared_battle(state)
        result = MissionChain().complete_mission(state, battle, rng=_FixedRng(0.1))
        assert result.loot == ["mlaser"] and state.inventory == ["mlaser"]  # 0.1 < 30% 掉落
        assert result.rp_salvage > 0 and result.rp_reward == 25  # salvage+reward 同入口入账
        assert state.mission_index == 1

    def test_complete_mission_without_rng_keeps_loot_empty(self) -> None:
        state = start_campaign()
        battle = self._cleared_battle(state)
        result = MissionChain().complete_mission(state, battle)
        assert result.loot == [] and state.inventory == []  # 缺省不收：库存零副作用


class TestCBillsDisplayMapping:
    def test_u22_cbills_single_point_mapping_and_storage_key_unchanged(self) -> None:
        """U22：展示层单点输出 "C-Bills"（面板槽位/结算/简报同源 C_BILLS）；
        存储键保持 requisition_points（旧档零迁移）。"""
        assert C_BILLS == "C-Bills"
        assert currency_slot_text(130) == "C-Bills: 130"  # 面板槽位单点映射
        # 结算 overlay 同源（窗口结算展示面）
        state = start_campaign()
        state.requisition_points = 130
        result = MissionResult(
            mission_id="m1_river_crossing",
            victory=True,
            rp_reward=25,
            rp_salvage=9,
            lost_unit_ids=[],
            survivor_ids=[],
        )
        _title, lines = _settlement_overlay(state, result)
        assert any(f"{C_BILLS} +25 reward +9 salvage = 130" in line for line in lines)
        # 简报账本行同源（2.33 三区块，draw_briefing 消费）
        briefing = build_briefing_data("m1", "渡河突破口", None, (), None, state.requisition_points)
        assert briefing.c_bills == 130
        # 存储键零迁移：to_dict 键名保持 requisition_points；旧档缺新键加载不炸
        data = state.to_dict()
        assert "requisition_points" in data and "c_bills" not in data
        assert CampaignState.from_dict(data).requisition_points == 130
