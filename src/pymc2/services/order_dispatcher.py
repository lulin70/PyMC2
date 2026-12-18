"""指令分发器：TacticalOrder 单一入口，按类型路由到 BattleService 能力（M2）。

MC2 参照：tacordr 层指令为纯数据对象，可序列化；指令日志（环形队列）保留
最近 2000 条，为回放系统（同一指令序列重放结果一致）与 M4 AI 复盘保留通道。

2.15 框选散开（M3）：多单位 MOVE_TO_POINT（≥ SPREAD_MIN_UNITS）目标点改 3×3
网格散点分配（单位距目标最近优先 + 占位校验，格距 2 tile 构造性满足 DOD 间距
≥2 tile）；>9 单位网格外沿 +x 线性补位不崩。散开在执行时计算（暂停缓冲指令
恢复后重算，落点随当时占位自适应）；落点互异天然避开同点堆叠对冲（不阻塞
让路协商语义）。
"""

from __future__ import annotations

import math
from collections import deque

from pymc2.domain.entities.mech import MAP_TILES, TILE_SIZE_PX, FireMode
from pymc2.domain.entities.unit import Unit
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType, TacticalOrder
from pymc2.services.battle_service import BattleService

ORDER_LOG_MAXLEN = 2000

# 2.15 散开参数：3 单位起散开（2 单位同点移动为存量回归钉语义，保持堆叠）；
# 3×3 网格格距 2 tile（DOD 间距 ≥2 tile 构造性满足）。
SPREAD_MIN_UNITS = 3
SPREAD_CELL_STEP_TILES = 2
# 3×3 网格格位偏移（近目标优先序：中心 → 正交四格 → 斜角四格，确定性 tie-break）。
_SPREAD_GRID: tuple[tuple[int, int], ...] = tuple(
    sorted(
        ((dx, dy) for dx in (-2, 0, 2) for dy in (-2, 0, 2)),
        key=lambda cell: (cell[0] * cell[0] + cell[1] * cell[1], cell[1], cell[0]),
    )
)


def _spread_cell(index: int, tile_x: int, tile_y: int) -> tuple[int, int]:
    """第 index 个格位（0 起）：前 9 个走 3×3 网格，其后沿 +x 线性补位（格距不变）；
    越界钳制地图内（钳制撞格由调用方 used 集去重）。"""
    if index < len(_SPREAD_GRID):
        dx, dy = _SPREAD_GRID[index]
    else:
        dx, dy = (index - len(_SPREAD_GRID) + 1) * SPREAD_CELL_STEP_TILES, 0
    return (
        max(0, min(MAP_TILES - 1, tile_x + dx)),
        max(0, min(MAP_TILES - 1, tile_y + dy)),
    )


class OrderDispatcher:
    """战术指令分发器：dispatch(order, battle) 单一入口，所有指令（含失败）入日志。"""

    def __init__(self, *, log_maxlen: int = ORDER_LOG_MAXLEN) -> None:
        self._order_log: deque[TacticalOrder] = deque(maxlen=log_maxlen)

    @property
    def order_log(self) -> tuple[TacticalOrder, ...]:
        """当前指令日志快照（旧→新）。"""
        return tuple(self._order_log)

    def issue_move(
        self,
        unit_ids: tuple[str, ...],
        target_tile: tuple[int, int],
        battle: BattleService,
        *,
        origin: OrderOrigin = OrderOrigin.PLAYER,
    ) -> bool:
        """契约 API（2.15）：多单位移动散点化入口——构造 MOVE_TO_POINT 经 dispatch
        （散开逻辑在 _dispatch_move 执行时统一生效）。"""
        return self.dispatch(
            TacticalOrder(
                order_type=OrderType.MOVE_TO_POINT,
                unit_ids=tuple(unit_ids),
                origin=origin,
                target_tile=target_tile,
                target_unit_id=None,
            ),
            battle,
        )

    def spread_assignments(
        self, unit_ids: tuple[str, ...], target_tile: tuple[int, int], battle: BattleService
    ) -> tuple[tuple[str, tuple[float, float]], ...]:
        """散点分配（U9/U10 断言面）：单位 → (unit_id, 目标像素中心) 序列。

        单位按距目标 tile 最近优先（tie 按 unit_id 稳定）；格位近目标优先 +
        占位校验（现存存活单位的 tile，非本次移动单位）+ 已用格去重；
        少于 SPREAD_MIN_UNITS → 全员同点（存量堆叠语义）。
        """
        tile_x, tile_y = target_tile
        center_px = (tile_x * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile_y * TILE_SIZE_PX + TILE_SIZE_PX / 2)
        units: list[Unit] = []
        for uid in unit_ids:
            unit = battle.get(uid)
            if unit is not None:
                units.append(unit)
        if len(units) < SPREAD_MIN_UNITS:
            return tuple((unit.id, center_px) for unit in units)
        ordered = sorted(
            units,
            key=lambda unit: (math.hypot(unit.x - center_px[0], unit.y - center_px[1]), unit.id),
        )
        moving_tiles = {unit.tile for unit in ordered}
        occupied = {unit.tile for unit in battle.mechs.values() if unit.alive and unit.tile not in moving_tiles}
        used: set[tuple[int, int]] = set()
        assignments: list[tuple[str, tuple[float, float]]] = []
        for unit in ordered:
            cell = (tile_x, tile_y)
            for candidate_index in range(len(_SPREAD_GRID) + len(ordered)):
                candidate = _spread_cell(candidate_index, tile_x, tile_y)
                if candidate in used or candidate in occupied:
                    continue
                cell = candidate
                break
            used.add(cell)
            assignments.append(
                (unit.id, (cell[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, cell[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2))
            )
        return tuple(assignments)

    def dispatch(self, order: TacticalOrder, battle: BattleService) -> bool:
        """分发一条指令；返回是否有至少一个单位成功执行。"""
        self._order_log.append(order)
        match order.order_type:
            case OrderType.MOVE_TO_POINT:
                return self._dispatch_move(order, battle)
            case OrderType.ATTACK_OBJECT:
                return self._dispatch_attack(order, battle)
            case OrderType.HOLD_FIRE:
                return self._apply_fire_mode(order, battle, FireMode.HOLD)
            case OrderType.FIRE_FREE:
                return self._apply_fire_mode(order, battle, FireMode.FREE)
            case OrderType.FIRE_HOLD:
                # M2 与 HOLD_FIRE 同效（fire_mode=HOLD）；MC2 双枚举为 M4 细化预留。
                return self._apply_fire_mode(order, battle, FireMode.HOLD)
            case OrderType.GUARD:
                return self._dispatch_guard(order, battle)
            case OrderType.STOP:
                return self._dispatch_stop(order, battle)
            # H3 指令集扩全（tacordr.h TACTICAL_ORDER_* 直源）。
            case OrderType.CAPTURE:
                return self._dispatch_capture(order, battle)
            case OrderType.WITHDRAW:
                return self._dispatch_unit_action(order, battle, "withdraw_mech")
            case OrderType.EJECT:
                return self._dispatch_unit_action(order, battle, "eject_mech")
            case OrderType.POWER_DOWN:
                return self._dispatch_power(order, battle, powered=False)
            case OrderType.POWER_UP:
                return self._dispatch_power(order, battle, powered=True)
            # H4 后勤指令（tacordr.h TACTICAL_ORDER_RECOVER/GETFIXED 直源）。
            case OrderType.RECOVER:
                if order.target_unit_id is None or not order.unit_ids:
                    return False
                return battle.recover_mech(order.unit_ids[0], order.target_unit_id)
            case OrderType.GETFIXED:
                if order.target_tile is None or not order.unit_ids:
                    return False
                return battle.get_fixed(order.unit_ids[0], order.target_tile)
        return False  # 未知类型（预留扩展位）

    def _dispatch_move(self, order: TacticalOrder, battle: BattleService) -> bool:
        if order.target_tile is None:
            return False
        if len(order.unit_ids) >= SPREAD_MIN_UNITS:
            assignments = self.spread_assignments(order.unit_ids, order.target_tile, battle)
        else:
            tile_x, tile_y = order.target_tile
            center = (tile_x * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile_y * TILE_SIZE_PX + TILE_SIZE_PX / 2)
            assignments = tuple((uid, center) for uid in order.unit_ids)
        executed = False
        for uid, (x, y) in assignments:
            if battle.move_mech(uid, x, y):
                executed = True
        return executed

    def _dispatch_attack(self, order: TacticalOrder, battle: BattleService) -> bool:
        if order.target_unit_id is None:
            return False
        executed = False
        for uid in order.unit_ids:
            if battle.fire_at(uid, order.target_unit_id, aim_location=order.aim_location):  # H2 部位瞄准透传
                attacker = battle.get(uid)
                if attacker is not None:
                    attacker.attack_target_id = order.target_unit_id
                executed = True
        return executed

    def _apply_fire_mode(self, order: TacticalOrder, battle: BattleService, mode: FireMode) -> bool:
        executed = False
        for uid in order.unit_ids:
            if battle.set_fire_mode(uid, mode):
                executed = True
        return executed

    def _dispatch_guard(self, order: TacticalOrder, battle: BattleService) -> bool:
        executed = False
        for uid in order.unit_ids:
            if battle.set_guard(uid):
                executed = True
        return executed

    def _dispatch_stop(self, order: TacticalOrder, battle: BattleService) -> bool:
        executed = False
        for uid in order.unit_ids:
            if battle.stop_mech(uid):
                executed = True
        return executed

    def _dispatch_capture(self, order: TacticalOrder, battle: BattleService) -> bool:
        """H3 占领：target_tile = 可占领建筑 tile（首个选中单位执行——占领单点语义）。"""
        if order.target_tile is None or not order.unit_ids:
            return False
        return battle.capture_object(order.unit_ids[0], order.target_tile)

    def _dispatch_unit_action(self, order: TacticalOrder, battle: BattleService, method: str) -> bool:
        """H3 单位动作（withdraw/eject）：逐选中单位调用 service 同名方法。"""
        executed = False
        for uid in order.unit_ids:
            if getattr(battle, method)(uid):
                executed = True
        return executed

    def _dispatch_power(self, order: TacticalOrder, battle: BattleService, *, powered: bool) -> bool:
        """H3 停机/启机（KEY_PRIOR/NEXT 直源语义）。"""
        executed = False
        for uid in order.unit_ids:
            if battle.set_powered(uid, powered):
                executed = True
        return executed
