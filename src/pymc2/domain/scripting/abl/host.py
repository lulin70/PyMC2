"""准 ABL 宿主函数注册表（W8 S4，D4，对齐 code/ablmc2.cpp ABLi_addFunction 语义）。

注册项 = name / returns / params 签名串 / host 回调（签名串字符对齐 ablmc2.cpp L6693 格式：
"iir" = (int, int) -> real；本实现字符集 i=int, r=real, b=bool, c=字符串）。
调用时签名校验；未注册/签名不符 → AblRuntimeError 显式报错（FR-2.3，不静默 no-op）。

回调统一签名 ``(battle, args) -> value``（D4）：battle 由解释器每帧透传（BattleService
公开 API 零语义改动）；任务级状态（tick 计数/计时器/全局槽/目标集）经 HostContext
在注册工厂 `register_default_host_functions` 闭包捕获。

P0 集 15 项（D4 清单，重写脚本所需）：gettime/getid/getenemycount/objectexists/
objectstatus/objectcreate/settimer/checktimer/setobjectivestatus/getglobalvalue/
setglobalvalue/ordermoveto/orderattackobject/distancetoposition/inarea。
P1 集（≤10，按重写脚本实测增补）：getarmorpts/orderwait。
对照表（函数名/签名/行为/差异）见本模块 P0_HOST_FUNCTIONS 文档注释。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pymc2.domain.scripting.abl.lexer import AblRuntimeError
from pymc2.domain.scripting.objective import ObjectiveStatus

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pymc2.domain.entities.unit import Unit
    from pymc2.services.battle_service import BattleService

# ------------------------------------------------------------------ 原版常量对齐

# ablmc2.cpp execSetTimer：SCENARIO_TIMER_1..8（mission.h L107-114）；越界 → 计时器 0（暂存）。
SCENARIO_TIMER_FIRST = 7
SCENARIO_TIMER_LAST = SCENARIO_TIMER_FIRST + 7
MAX_TIMERS = 32  # mclib/timing.h L29

# ablmc2.cpp execGetGlobalValue：globalMissionValues[0..MAX_GLOBAL_MISSION_VALUES)，越界静默 0。
MAX_GLOBAL_MISSION_VALUES = 50  # code/mission.h L384

# objective.h L77-81 objective_status_type。
OS_UNDETERMINED = 0
OS_SUCCESSFUL = 1
OS_FAILED = 2

# mclib/objstatus.h L11-20 ObjectStatusType。
OBJECT_STATUS_NORMAL = 0
OBJECT_STATUS_DISABLED = 1
OBJECT_STATUS_DESTROYED = 2

# 签名串字符集（对齐 ablmc2.cpp L6693 格式；c=字符串为本实现增补，§6 留痕）。
_RETURN_CHARS = frozenset({"", "i", "r", "b", "c"})
_PARAM_CHARS = frozenset({"i", "r", "b", "c"})

# 动作类宿主函数（调用即记 tick 事件，事件格式 f"{name}:{arg1}:{arg2}..."，I3/I4 断言源）。
ACTION_EVENT_FUNCTIONS: frozenset[str] = frozenset(
    {
        "objectcreate",
        "setobjectivestatus",
        "ordermoveto",
        "orderattackobject",
        "setglobalvalue",
    }
)


class HostContext:
    """任务级脚本状态（宿主函数与解释器共享的会话数据，W4 留痕口径：脚本状态不入档）。

    script_globals：解释器命名全局的同一 dict 对象（FR-1.3 宿主侧读写桥；
    由 AblInterpreter.__init__ 注入，可绑定 CampaignState.mission_globals 实现存档恢复）。
    pending_units：objectcreate 备用单位表（原版 Exists=0 对象语义：入局前 objectexists=0）。
    """

    def __init__(self) -> None:
        self.tick_count: int = 0
        self.timers: dict[int, int] = {}  # timer_id → 到期 tick（settimer 语义）
        self.global_values: dict[int, float] = {}  # globalMissionValues 槽位（≤50）
        self.objectives: Any | None = None  # ObjectiveSet（setobjectivestatus 写入目标）
        self.script_globals: dict[str, int | float | bool] = {}
        self.self_unit_id: str = ""  # getid 返回（mission-level 缺省空串，§6 差异留痕）
        self.pending_units: dict[str, Unit] = {}

    def set_timer(self, timer_id: int, duration_ticks: int, now_tick: int) -> None:
        """settimer 语义：有效号 7..14，越界落到 0 号暂存计时器（ablmc2.cpp L2455 同款）。"""
        if timer_id < SCENARIO_TIMER_FIRST or timer_id > SCENARIO_TIMER_LAST:
            timer_id = 0
        self.timers[timer_id] = now_tick + duration_ticks

    def check_timer(self, timer_id: int) -> int:
        """checktimer 语义：剩余 tick（到期 0；负值钳 0，ablmc2.cpp L2481 同款）。"""
        expiry = self.timers.get(timer_id, 0)
        return max(0, expiry - self.tick_count)


@dataclass(frozen=True)
class HostFunction:
    """宿主函数注册项（ABLi_addFunction 语义）：签名串 + 回调 + 事件标记。"""

    name: str
    returns: str  # "" = 无返回（原版 NULL）；"i"/"r"/"b"/"c"
    params: str  # "" = 无参；如 "cr" = (字符串, 实数)
    fn: Callable[..., Any]  # (battle, *args) -> value
    event: bool = False  # True = 动作类（调用记 tick 事件）


class AblHost:
    """宿主函数注册表：register 校验签名串；call 校验实参并分发（D4/U6/U19/U20）。"""

    def __init__(self) -> None:
        self._functions: dict[str, HostFunction] = {}

    def register(self, name: str, returns: str, params: str, fn: Callable[..., Any], *, event: bool = False) -> None:
        """注册宿主函数：签名串字符集校验（"iir"/"r"/"b" 等格式，U6）。"""
        if name in self._functions:
            raise ValueError(f"host function already registered: {name!r}")
        if returns not in _RETURN_CHARS:
            raise ValueError(f"invalid returns signature {returns!r} for {name!r} (chars: i/r/b/c/empty)")
        if any(char not in _PARAM_CHARS for char in params):
            raise ValueError(f"invalid params signature {params!r} for {name!r} (chars: i/r/b/c)")
        self._functions[name] = HostFunction(name=name, returns=returns, params=params, fn=fn, event=event)

    def function(self, name: str) -> HostFunction:
        """查询注册项（未注册 → AblRuntimeError，FR-2.3/U20）。"""
        entry = self._functions.get(name)
        if entry is None:
            raise AblRuntimeError(f"unknown host function {name!r} (not in P0/P1 whitelist)", 0)
        return entry

    def call(self, battle: BattleService | None, name: str, args: Sequence[Any], line: int) -> Any:
        """调用宿主函数：签名校验（实参数量与类型逐位比对，U19）→ 回调分发。"""
        entry = self._functions.get(name)
        if entry is None:
            raise AblRuntimeError(
                f"unknown host function {name!r} (not in P0/P1 whitelist, ablmc2.cpp 238 函数复刻分级口径)",
                line,
            )
        if len(args) != len(entry.params):
            raise AblRuntimeError(
                f"{name}() expects {len(entry.params)} args ({entry.params!r}), got {len(args)}", line
            )
        checked: list[Any] = []
        for index, (char, value) in enumerate(zip(entry.params, args, strict=True)):
            checked.append(self._checked_arg(name, index, char, value, line))
        result = entry.fn(battle, *checked)
        return self._checked_result(name, entry.returns, result, line)

    def _checked_arg(self, name: str, index: int, char: str, value: Any, line: int) -> Any:
        """单实参类型校验：i=int（bool 不作 int 计）、r=int|float（整→实收窄）、b=bool、c=str。"""
        valid = (
            (char == "i" and isinstance(value, int) and not isinstance(value, bool))
            or (char == "r" and isinstance(value, (int, float)) and not isinstance(value, bool))
            or (char == "b" and isinstance(value, bool))
            or (char == "c" and isinstance(value, str))
        )
        if not valid:
            raise AblRuntimeError(
                f"{name}() arg {index + 1} expects {char!r}, got {type(value).__name__} {value!r}", line
            )
        return float(value) if char == "r" and isinstance(value, int) else value

    def _checked_result(self, name: str, returns: str, result: Any, line: int) -> Any:
        """返回值校验：void 函数必须返回 None；带返回按声明字符校验（整→实收窄）。"""
        if returns == "":
            if result is not None:
                raise AblRuntimeError(f"{name}() declares no return but returned {result!r}", line)
            return None
        if result is None:
            raise AblRuntimeError(f"{name}() returned None but declares {returns!r}", line)
        if returns == "r" and isinstance(result, int) and not isinstance(result, bool):
            return float(result)
        valid = (
            (returns == "i" and isinstance(result, int) and not isinstance(result, bool))
            or (returns == "r" and isinstance(result, float))
            or (returns == "b" and isinstance(result, bool))
            or (returns == "c" and isinstance(result, str))
        )
        if not valid:
            raise AblRuntimeError(f"{name}() declares return {returns!r}, got {type(result).__name__}", line)
        return result


# ------------------------------------------------------------------ 单位查询辅助（battle 公开字段，零语义改动）


def _unit(battle: BattleService, unit_id: str) -> Unit | None:
    """单位查询：battle.mechs 直读（公开字段）。空串/未知 → None。"""
    if not unit_id:
        return None
    return battle.mechs.get(unit_id)


def _faction_of(unit: Unit) -> str:
    return unit.faction.value


def _hostile_alive_count(battle: BattleService, faction_value: str) -> int:
    """指定阵营的敌方存活单位数（battle 公开字段聚合）。"""
    return sum(1 for unit in battle.mechs.values() if unit.faction.value != faction_value and unit.alive)


# ------------------------------------------------------------------ P0/P1 宿主函数实现
#
# P0 对照表（FR-2.1：函数名 / 签名 / 行为 / 差异——原版 ablmc2.cpp exec* 实现）：
# gettime            "" -> r   tick 计数（原版 mission->actualTime 秒；PyMC2 tick_hook 无 dt，
#                              按 30FPS tick 口径换算由脚本侧负责，§6 留痕）
# getid              "" -> c   挂载单位 id（原版 CurObject->getPartId() 整型；mission-level
#                              无挂载对象 → 空串；PyMC2 单位 id 为字符串，§6 留痕）
# getenemycount      c -> i    参照单位阵营的敌方存活数（原版为该队感知接触数；PyMC2 无
#                              感知系统 → 存活数近似；空串/未知 id → 全局敌方存活数）
# objectexists       c -> i    id 在 battle.mechs → 1（阵亡仍存在，原版 getExists 语义）；
#                              未入局（pending/未知）→ 0
# objectstatus       c -> i    原版 ObjectStatusType：存活 NORMAL=0 / 阵亡 DESTROYED=2；
#                              PyMC2 无 DISABLED 判定（热量关机不映射，§6 留痕）
# objectcreate       c -> c    pending_units 中的备用单位入局 → 返回 id；已存在/未知 → 空串
#                              （原版 setExists(true) + 返回 objectId，L2206 同构；原版整型
#                              objectId → PyMC2 字符串 id，失败 0 → 空串，§6 留痕）
# settimer           i i -> i  计时器 7..14 有效，越界落 0 号；时长按 tick（原版秒，§6 留痕）
# checktimer         i -> r    剩余 tick（钳 0）；未设置 → 0（原版 getCurrentTime 语义）
# setobjectivestatus i i -> i  目标序号(1 起) → OS_* 状态写 ObjectiveSet；未知目标 → -1
# getglobalvalue     i -> r    globalMissionValues 槽位读取，越界 0.0（L3402 同构）
# setglobalvalue     i r -> "" 槽位写入，越界静默（L3421 同构）
# ordermoveto        c r r -> i 单位移动指令 → battle.move_mech（公开 API）；失败 0
# orderattackobject  c c -> i  写 Unit.attack_target_id（自动交战既有消费点）；失败 0
#                               （原版 iiiib 签名的 range/engageRadius/b 三参省略，§6 留痕）
# distancetoposition c r r -> r 单位到点欧氏距离（px；原版米，§6 留痕）；未知单位 -1.0
# inarea             c r r r i -> b  单位位于圆域（半径 px）；minIn 参数对单对象无群组语义，
#                               仅签名兼容（原版 -1=全员须在内，§6 留痕）；原版 "iRri" 的
#                               R=实数指针（三元组）不支持 → 摊平为 (x, y) 两实参，§6 留痕
#
# P1（重写脚本实测增补）：
# getarmorpts        c -> i    单位 hull 聚合余量（原版装甲点数 → PyMC2 hull 口径，§6 留痕）
# orderwait          c i -> i  原版 "rb" 停等指令；PyMC2 映射 stop_mech + 帧数参数忽略


def register_default_host_functions(host: AblHost, context: HostContext) -> None:
    """P0+P1 全量注册（回调闭包捕获 context；battle 参数由解释器每帧透传）。"""

    def _gettime(_battle: BattleService | None) -> float:
        return float(context.tick_count)

    def _getid(_battle: BattleService | None) -> str:
        return context.self_unit_id

    def _getenemycount(battle: BattleService | None, unit_id: str) -> int:
        if battle is None:
            return 0
        unit = _unit(battle, unit_id)
        if unit is None:
            return sum(1 for other in battle.mechs.values() if other.faction.value == "enemy" and other.alive)
        return _hostile_alive_count(battle, _faction_of(unit))

    def _objectexists(battle: BattleService | None, unit_id: str) -> int:
        return 1 if battle is not None and unit_id in battle.mechs else 0

    def _objectstatus(battle: BattleService | None, unit_id: str) -> int:
        unit = _unit(battle, unit_id) if battle is not None else None
        if unit is None:
            return -1
        return OBJECT_STATUS_NORMAL if unit.alive else OBJECT_STATUS_DESTROYED

    def _objectcreate(battle: BattleService | None, unit_id: str) -> str:
        if battle is None or unit_id in battle.mechs:
            return ""
        unit = context.pending_units.get(unit_id)
        if unit is None:
            return ""
        battle.add_mech(unit)
        return unit_id

    def _settimer(_battle: BattleService | None, timer_id: int, duration_ticks: int) -> int:
        context.set_timer(timer_id, duration_ticks, context.tick_count)
        return timer_id

    def _checktimer(_battle: BattleService | None, timer_id: int) -> float:
        return float(context.check_timer(timer_id))

    def _setobjectivestatus(_battle: BattleService | None, objective_num: int, status: int) -> int:
        objectives = context.objectives
        if objectives is None or not 1 <= objective_num <= len(objectives.objectives):
            return -1
        objective = objectives.objectives[objective_num - 1]
        if status == OS_SUCCESSFUL:
            objective.status = ObjectiveStatus.COMPLETED
        elif status == OS_FAILED:
            objective.status = ObjectiveStatus.FAILED
        return status

    def _getglobalvalue(_battle: BattleService | None, index: int) -> float:
        if 0 <= index < MAX_GLOBAL_MISSION_VALUES:
            return context.global_values.get(index, 0.0)
        return 0.0

    def _setglobalvalue(_battle: BattleService | None, index: int, value: float) -> None:
        if 0 <= index < MAX_GLOBAL_MISSION_VALUES:
            context.global_values[index] = value

    def _ordermoveto(battle: BattleService | None, unit_id: str, x: float, y: float) -> int:
        if battle is None or not battle.move_mech(unit_id, x, y):
            return 0
        return 1

    def _orderattackobject(battle: BattleService | None, unit_id: str, target_id: str) -> int:
        unit = _unit(battle, unit_id) if battle is not None else None
        target = _unit(battle, target_id) if battle is not None else None
        if unit is None or target is None or not unit.alive or not target.alive:
            return 0
        unit.attack_target_id = target_id
        return 1

    def _distancetoposition(battle: BattleService | None, unit_id: str, x: float, y: float) -> float:
        unit = _unit(battle, unit_id) if battle is not None else None
        if unit is None:
            return -1.0
        return math.hypot(unit.x - x, unit.y - y)

    def _inarea(battle: BattleService | None, unit_id: str, x: float, y: float, radius: float, _min_in: int) -> bool:
        unit = _unit(battle, unit_id) if battle is not None else None
        if unit is None:
            return False
        return math.hypot(unit.x - x, unit.y - y) <= radius

    def _getarmorpts(battle: BattleService | None, unit_id: str) -> int:
        unit = _unit(battle, unit_id) if battle is not None else None
        if unit is None:
            return -1
        return int(unit.hull)

    def _orderwait(battle: BattleService | None, unit_id: str, _frames: int) -> int:
        if battle is None or not battle.stop_mech(unit_id):
            return 0
        return 1

    registry: tuple[tuple[str, str, str, Callable[..., Any], bool], ...] = (
        ("gettime", "r", "", _gettime, False),
        ("getid", "c", "", _getid, False),
        ("getenemycount", "i", "c", _getenemycount, False),
        ("objectexists", "i", "c", _objectexists, False),
        ("objectstatus", "i", "c", _objectstatus, False),
        ("objectcreate", "c", "c", _objectcreate, True),
        ("settimer", "i", "ii", _settimer, False),
        ("checktimer", "r", "i", _checktimer, False),
        ("setobjectivestatus", "i", "ii", _setobjectivestatus, True),
        ("getglobalvalue", "r", "i", _getglobalvalue, False),
        ("setglobalvalue", "", "ir", _setglobalvalue, True),
        ("ordermoveto", "i", "crr", _ordermoveto, True),
        ("orderattackobject", "i", "cc", _orderattackobject, True),
        ("distancetoposition", "r", "crr", _distancetoposition, False),
        ("inarea", "b", "crrri", _inarea, False),
        # P1（重写脚本实测增补）
        ("getarmorpts", "i", "c", _getarmorpts, False),
        ("orderwait", "i", "ci", _orderwait, False),
    )
    for name, returns, params, fn, event in registry:
        host.register(name, returns, params, fn, event=event)


def create_default_host(context: HostContext) -> AblHost:
    """工厂：P0+P1 注册齐全的 AblHost（绑定 HostContext）。"""
    host = AblHost()
    register_default_host_functions(host, context)
    return host
