"""驾驶员技能模型（M4 双计数成长 + W8 D5 三技能/五军衔扩展）。

参照 PyCC2 Wave 2 的 VeteranSkillStats 模式（MC2 Warrior numSkillUses/
numSkillSuccesses 双计数，warrior.h L705-706），W8 对齐 warrior.h 技能面：
- PilotSkill：三技能枚举 PILOTING/SENSORS/GUNNERY（warrior.h L184-186）；
- PilotRank：五军衔档 0-4 → GREEN/REGULAR/VETERAN/ELITE/ACE（L199-205）；
- SkillStats：单技能的双计数（uses 开火次数 / successes 命中次数）。
- Pilot：挂载于 Mech.pilot（可选，缺省无驾驶员 → 弹道技能系数中性 1.0）。

rank 口径（D5）：显式 rank 以分配为准（对齐原版「rank 即配置」语义，L709 skillRank
为存值）；gunnery_rank 派生成长（kills/命中率）保留为展示口径。弹道消费点
combat_skill_rank = max(显式 rank 换算 GUNNERY_RANK_PER_STEP, 派生成长值)——显式 rank
抬升下限不降低派生值（存量 test_ballistic 以 kills 构造 rank 的语义保持零改动，
换算系数 S4 定案留痕于 W8 设计 §6）。piloting/sensors 本波数据模型就绪、消费点
预留（PyMC2 无 sensor/驾驶检定系统，2.28 远期）——复刻程度诚实记录：三技能可视/
可分配，1/3 实消费。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Any

MAX_GUNNERY_RANK = 5.0
KILL_RANK_WEIGHT = 0.25
HIT_RATE_RANK_WEIGHT = 2.0

# W8 D5：显式 rank（0-4）→ 派生刻度（0.0-5.0）换算系数（S4 定案，设计 §6 留痕）。
GUNNERY_RANK_PER_STEP = 1.25
MAX_RANK = 4


class PilotSkill(Enum):
    """驾驶员三技能（warrior.h L184-186 对齐：MWS_PILOTING/SENSORS/GUNNERY）。

    gunnery 为实消费技能（弹道命中率系数）；piloting/sensors 数据模型就绪，
    消费点预留（2.28 远期）。
    """

    PILOTING = "piloting"
    SENSORS = "sensors"
    GUNNERY = "gunnery"


class PilotRank(IntEnum):
    """五军衔档（warrior.h L199-205 对齐）：0=GREEN ... 4=ACE。"""

    GREEN = 0
    REGULAR = 1
    VETERAN = 2
    ELITE = 3
    ACE = 4


@dataclass(slots=True)
class SkillStats:
    """单技能 use/success 双计数（MC2 numSkillUses 模式）：命中率按比值派生。"""

    uses: int = 0
    successes: int = 0


class Pilot:
    """驾驶员：显式三技能 rank（分配口径）+ gunnery 双计数成长（展示口径）+ kills。"""

    def __init__(self, name: str = "unnamed", *, rank: int = 0) -> None:
        self.name = name
        self.kills: int = 0
        # 三技能显式 rank（0-4）：构造按统一档位播种（D6 面板读，assign 口径）。
        self.ranks: dict[PilotSkill, int] = {skill: int(rank) for skill in PilotSkill}
        self.skill_stats: dict[PilotSkill, SkillStats] = {PilotSkill.GUNNERY: SkillStats()}

    def set_rank(self, skill: PilotSkill, rank: int) -> None:
        """设置单技能军衔档（0-4 越界显式报错，不静默钳制）。"""
        if not 0 <= rank <= MAX_RANK:
            raise ValueError(f"rank out of range [0, {MAX_RANK}]: {rank}")
        self.ranks[skill] = int(rank)

    def rank_of(self, skill: PilotSkill) -> int:
        """单技能军衔档（0-4）。"""
        return self.ranks[skill]

    def record_shot(self, hit: bool) -> None:
        """记录一次开火：uses 必增；命中时 successes 同增（双计数成长源）。"""
        stats = self.skill_stats.setdefault(PilotSkill.GUNNERY, SkillStats())
        stats.uses += 1
        if hit:
            stats.successes += 1

    def record_kill(self) -> None:
        """记录一次击杀（kills 只增不减，rank 的单调上升分量）。"""
        self.kills += 1

    @property
    def gunnery_hit_rate(self) -> float:
        """gunnery 命中率（successes / uses）；未开火时 0.0。"""
        stats = self.skill_stats.get(PilotSkill.GUNNERY)
        if stats is None or stats.uses == 0:
            return 0.0
        return stats.successes / stats.uses

    @property
    def gunnery_rank(self) -> float:
        """派生成长 rank（0.0-5.0）：kills*0.25 + hit_rate*2.0，封顶 5.0（展示口径）。

        击杀分量单调不减；命中率分量随双计数比值波动（全部命中场景下单调）。
        """
        return min(MAX_GUNNERY_RANK, self.kills * KILL_RANK_WEIGHT + self.gunnery_hit_rate * HIT_RATE_RANK_WEIGHT)

    @property
    def combat_skill_rank(self) -> float:
        """弹道消费 rank（0.0-5.0，hit_probability/skill_multiplier 消费点）。

        max(显式 gunnery rank 换算, 派生成长值)：显式分配抬升下限、派生成长保留
        上行空间（存量 kills 构造语义零改动；换算 GUNNERY_RANK_PER_STEP=1.25，
        W8 设计 §6 留痕）。
        """
        configured = self.ranks[PilotSkill.GUNNERY] * GUNNERY_RANK_PER_STEP
        return max(configured, self.gunnery_rank)

    # ------------------------------------------------------------------ 序列化（M5 战役携带 + W8 FR-5.1）

    def to_dict(self) -> dict[str, Any]:
        """可 JSON 化快照：姓名 + kills + 三技能 rank + 各技能 use/success 双计数。"""
        return {
            "name": self.name,
            "kills": self.kills,
            "ranks": {skill.value: rank for skill, rank in self.ranks.items()},
            "skill_stats": {
                skill.value: {"uses": stats.uses, "successes": stats.successes}
                for skill, stats in self.skill_stats.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Pilot:
        """从快照重建驾驶员；未知技能键显式报错（存档损坏不静默吞掉）。

        W8 FR-5.1 旧档兼容：缺 ranks 键 → 全技能默认 GREEN(0)；缺单个技能键 → 0。
        """
        pilot = cls(str(data["name"]))
        pilot.kills = int(data["kills"])
        raw_ranks = dict(data.get("ranks", {}))
        for skill in PilotSkill:
            if skill.value in raw_ranks:
                pilot.set_rank(skill, int(raw_ranks[skill.value]))
        for key, stats in dict(data["skill_stats"]).items():
            pilot.skill_stats[PilotSkill(key)] = SkillStats(
                uses=int(stats["uses"]),
                successes=int(stats["successes"]),
            )
        return pilot
