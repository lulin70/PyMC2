"""W4 存档数据模型：战局全量快照 + JSON roundtrip（docs/W4_DESIGN_20261129.md §4）。

分层约束：本模块为纯数据与组装逻辑，零 pygame 依赖；IO 在 services/save_service.py。
序列化复用 M5 战役遗产（campaign_state.py）：整备档函数 + W4 战斗动态字段扩展。

ScriptEngine 重触发决策留痕（设计 §5）：脚本触发器状态不入档，读档后引擎重挂、
一次性事件可能重触发——副作用可接受（增援重复 = 额外敌人，不崩溃不卡进度）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pymc2.domain.elevation import MutableElevationGrid
from pymc2.domain.systems.ballistic import ShotRng
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import (
    CampaignState,
    projectile_from_dict,
    projectile_to_dict,
    unit_battle_from_dict,
    unit_battle_to_dict,
)

SCHEMA_VERSION = 1


@dataclass
class BattleSnapshot:
    """战局快照：高程网格 + 单位全量 + 飞行弹丸 + 选中列表 + 弹速参数 + 弹坑留痕。

    crater_tiles/crater_centers（2.18，W9 目检返工缺陷 2）：MutableElevationGrid 弹坑
    留痕随档序列化——渲染层径向渐变按留痕重算，读档回填后观感恢复；可选键，旧档
    缺键默认空（W8 先例：旧档兼容零迁移）。"""

    elevation: list[list[int]]
    units: list[dict[str, Any]]
    projectiles: list[dict[str, Any]]
    selected_ids: list[str]
    projectile_speed_px_s: float
    crater_tiles: list[list[int]] = field(default_factory=list)
    crater_centers: list[list[int]] = field(default_factory=list)


@dataclass
class SaveGame:
    """单槽存档：schema 版本 + 战役状态 + 战局快照 + RNG 状态（随机序列连续性）。"""

    version: int
    campaign: dict[str, Any]
    battle: BattleSnapshot
    rng_state: list[Any] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "campaign": self.campaign,
            "battle": {
                "elevation": self.battle.elevation,
                "units": self.battle.units,
                "projectiles": self.battle.projectiles,
                "selected_ids": self.battle.selected_ids,
                "projectile_speed_px_s": self.battle.projectile_speed_px_s,
                "crater_tiles": self.battle.crater_tiles,
                "crater_centers": self.battle.crater_centers,
            },
            "rng_state": self.rng_state,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SaveGame:
        version = int(data.get("version", -1))
        if version != SCHEMA_VERSION:
            raise ValueError(f"unsupported save schema version: {version}")
        battle = dict(data["battle"])
        return cls(
            version=version,
            campaign=dict(data["campaign"]),
            battle=BattleSnapshot(
                elevation=battle["elevation"],
                units=[dict(u) for u in battle["units"]],
                projectiles=[dict(p) for p in battle["projectiles"]],
                selected_ids=[str(s) for s in battle["selected_ids"]],
                projectile_speed_px_s=float(battle.get("projectile_speed_px_s", 400.0)),
                # 弹坑留痕可选键（旧档缺键默认空——W8 先例；JSON 往返为 list 形态）。
                crater_tiles=[[int(x), int(y)] for x, y in battle.get("crater_tiles", ())],
                crater_centers=[[int(x), int(y), int(radius)] for x, y, radius in battle.get("crater_centers", ())],
            ),
            rng_state=list(data["rng_state"]),
        )


def build_save(service: BattleService, campaign: CampaignState, rng: ShotRng) -> SaveGame:
    """从运行中战局组装存档（rng.getstate() 捕获随机序列位置，tester 评审项闭环）。

    弹坑留痕（W9 目检返工缺陷 2）：只读网格无 crater 属性 → getattr 默认空表
    （可选键口径）；MutableElevationGrid 留痕随档——读档渐变观感恢复。"""
    grid = service.elevation
    return SaveGame(
        version=SCHEMA_VERSION,
        campaign=campaign.to_dict(),
        battle=BattleSnapshot(
            elevation=[list(row) for row in service.elevation.rows],
            units=[unit_battle_to_dict(unit) for unit in service.mechs.values()],
            projectiles=[projectile_to_dict(p) for p in service.projectiles],
            selected_ids=list(service.selected_ids),
            projectile_speed_px_s=service.projectile_speed_px_s,
            crater_tiles=[[int(x), int(y)] for x, y in getattr(grid, "crater_tiles", ())],
            crater_centers=[[int(x), int(y), int(radius)] for x, y, radius in getattr(grid, "crater_centers", ())],
        ),
        rng_state=list(rng.getstate()),
    )


def restore_battle(save: SaveGame, rng: ShotRng) -> BattleService:
    """从存档重建 BattleService（新实例；dispatcher/tick_hook 由调用侧重挂）。

    2.18：高程重建为 MutableElevationGrid——elevation 数组即存档快照（含破坏结果），
    读档后弹坑破坏语义可用（只读网格行为逐字节兼容：is_flat/LOS/climb 同口径）。
    W9 目检返工缺陷 2：crater 留痕随档回填（restore_crater_trace）——渲染层弹坑
    渐变观感自动恢复（旧档缺键默认空，零迁移）。"""
    service = BattleService(
        rng=rng,
        elevation=MutableElevationGrid(save.battle.elevation),
        projectile_speed_px_s=save.battle.projectile_speed_px_s,
    )
    grid = service.elevation
    assert isinstance(grid, MutableElevationGrid)
    grid.restore_crater_trace(
        [(int(tile[0]), int(tile[1])) for tile in save.battle.crater_tiles],
        [(int(center[0]), int(center[1]), int(center[2])) for center in save.battle.crater_centers],
    )
    for unit_data in save.battle.units:
        unit = unit_battle_from_dict(unit_data)
        service.add_mech(unit)
    service.projectiles = [projectile_from_dict(p) for p in save.battle.projectiles]
    # 选中列表过滤阵亡/缺失 id（防御：存档点后单位可能已不在）。
    service.selected_ids = [sid for sid in save.battle.selected_ids if sid in service.mechs]
    # JSON 往返把 getstate() 的嵌套 tuple 变 list；setstate 严格要求 tuple 结构。
    # Python 3.11+ getstate() = (version:int, internalstate:tuple[int, ...])；
    # 旧版为 (version, internalstate, gauss_next)——两形态兼容恢复。
    if len(save.rng_state) == 2:
        rng.setstate((int(save.rng_state[0]), tuple(int(v) for v in save.rng_state[1])))
    else:
        rng.setstate((int(save.rng_state[0]), tuple(int(v) for v in save.rng_state[1]), save.rng_state[2]))
    return service
