"""W7 combat_hook 单测（W7_DESIGN §5 预览口径：三事件触发 / 默认 None 零扰动）。

D5：fire（弹丸入列后）/ impact（命中与否均发）/ destroy（killed=True）在既有
咽喉单点发出；hook 默认 None → 存量行为/测试零扰动（异常不吞由调用方语义保证）。
"""

from __future__ import annotations

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.services.battle_service import BattleService


class StaticRng:
    """固定随机源：value<概率 → 恒命中；value=1.0 → 恒偏离（确定可回归）。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2

    def getstate(self) -> object:
        return self.value

    def setstate(self, state: object) -> None:
        self.value = float(state)  # type: ignore[arg-type]


def _battle(rng: StaticRng, *, enemy_hull: int = 30) -> BattleService:
    service = BattleService(rng=rng)
    service.add_mech(Mech("a", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("gauss", 200, 500.0, 0.1)))
    service.add_mech(Mech("b", Faction.ENEMY, 300.0, 100.0, hull=enemy_hull, weapon=Weapon("ml", 5, 400.0, 9.9)))
    return service


def test_fire_event_payload() -> None:
    """fire 事件（弹丸入列后）：attacker_id/weapon_name/起点/target_id 随载荷。"""
    service = _battle(StaticRng(0.0))
    events: list[tuple[str, dict]] = []
    service.combat_hook = lambda kind, payload: events.append((kind, payload))
    assert service.fire_at("a", "b")
    assert len(service.projectiles) == 1
    assert [kind for kind, _payload in events] == ["fire"]
    payload = events[0][1]
    assert payload["attacker_id"] == "a"
    assert payload["weapon_name"] == "gauss"
    assert payload["wtype"] == "ballistic"  # A2：enum .value 小写（FXDirector 查表侧归一化）
    assert (payload["x"], payload["y"]) == (100.0, 100.0)
    assert payload["target_id"] == "b"


def test_impact_and_destroy_events() -> None:
    """impact 命中/偏离均发（will_hit/damage/location/弹着点）；击毁追加 destroy。"""
    service = _battle(StaticRng(0.0))  # 恒命中，伤害 200 > hull 30 → 一击击毁
    events: list[tuple[str, dict]] = []
    service.combat_hook = lambda kind, payload: events.append((kind, payload))
    assert service.fire_at("a", "b")
    for _ in range(60):
        service.tick(1 / 60)
    kinds = [kind for kind, _payload in events if kind != "radio"]  # G1 deathscream 走 radio 通道
    assert kinds == ["fire", "impact", "destroy"]
    impact = events[1][1]
    assert impact["will_hit"] is True
    assert impact["damage"] == 200
    assert (impact["impact_x"], impact["impact_y"]) == (300.0, 100.0)
    assert events[2][1]["target_id"] == "b"

    miss_service = _battle(StaticRng(1.0))  # 恒偏离：仅 impact（will_hit=False），无 destroy
    miss_events: list[tuple[str, dict]] = []
    miss_service.combat_hook = lambda kind, payload: miss_events.append((kind, payload))
    assert miss_service.fire_at("a", "b")
    for _ in range(60):
        miss_service.tick(1 / 60)
    assert [kind for kind, _payload in miss_events] == ["fire", "impact"]
    assert miss_events[1][1]["will_hit"] is False


def test_default_none_zero_disturbance() -> None:
    """默认 combat_hook=None：属性缺省 + 无 hook 战局零扰动（fire_at 正常）。"""
    service = _battle(StaticRng(0.0))
    assert service.combat_hook is None
    assert service.fire_at("a", "b")  # 无 hook 不抛、行为不变
    service.tick(1 / 60)
    assert len(service.projectiles) == 1
