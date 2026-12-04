"""准 ABL 脚本引擎（W8 S4，2.10）：Pascal-like 子集源文本直解释 + FSM + 宿主函数面。

公开契约（设计 §3）：
- :func:`load_abl_script` — 源文本 → :class:`~pymc2.domain.scripting.abl.parser.AblScript`
  （词法+语法+语义校验，错误含行号）；
- :class:`AblInterpreter` — FSM 逐帧求值（``tick(battle)``，trans 下一 tick 生效）；
- :class:`AblHost` — 宿主函数注册表（签名串校验，未注册/签名不符显式报错）；
- :class:`AblRuntimeError` / :class:`AblSyntaxError` — 运行时/语法错误（含行号）。

驱动：经 ``battle.tick_hook`` 逐帧评估（与 Trigger DSL 的 ScriptEngine 同挂点；
**两者互斥**——:func:`attach_script_engine` 守卫单一挂点，同一战局二选一，I1）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pymc2.domain.scripting.abl.host import (
    ACTION_EVENT_FUNCTIONS,
    MAX_GLOBAL_MISSION_VALUES,
    OBJECT_STATUS_DESTROYED,
    OBJECT_STATUS_DISABLED,
    OBJECT_STATUS_NORMAL,
    OS_FAILED,
    OS_SUCCESSFUL,
    OS_UNDETERMINED,
    SCENARIO_TIMER_FIRST,
    SCENARIO_TIMER_LAST,
    AblHost,
    HostContext,
    create_default_host,
    register_default_host_functions,
)
from pymc2.domain.scripting.abl.interpreter import LOOP_ITERATION_LIMIT, AblInterpreter
from pymc2.domain.scripting.abl.lexer import AblRuntimeError, AblSyntaxError
from pymc2.domain.scripting.abl.parser import MAX_NESTING_DEPTH, AblScript, load_abl_script, parse_abl_source

if TYPE_CHECKING:
    from collections.abc import Callable

    from pymc2.services.battle_service import BattleService

__all__ = [
    "ACTION_EVENT_FUNCTIONS",
    "AblHost",
    "AblInterpreter",
    "AblRuntimeError",
    "AblScript",
    "AblSyntaxError",
    "HOST_EVENT_NAMES",
    "HostContext",
    "LOOP_ITERATION_LIMIT",
    "MAX_GLOBAL_MISSION_VALUES",
    "MAX_NESTING_DEPTH",
    "OBJECT_STATUS_DESTROYED",
    "OBJECT_STATUS_DISABLED",
    "OBJECT_STATUS_NORMAL",
    "OS_FAILED",
    "OS_SUCCESSFUL",
    "OS_UNDETERMINED",
    "SCENARIO_TIMER_FIRST",
    "SCENARIO_TIMER_LAST",
    "attach_script_engine",
    "create_default_host",
    "load_abl_script",
    "parse_abl_source",
    "register_default_host_functions",
]

HOST_EVENT_NAMES = ACTION_EVENT_FUNCTIONS  # 动作类宿主函数事件别名（对照表/I3-I4 断言源）


def attach_script_engine(battle: BattleService, engine_tick: Callable[[BattleService], object]) -> None:
    """双引擎互斥挂载守卫（I1）：tick_hook 单挂点——已被占用（Trigger DSL 或 ABL）
    时显式报错，同一战局不双评估（设计 §1）。存量 ScriptEngine.attach 改经本守卫
    （行为等价：fresh battle 挂载路径逐字节一致）。"""
    if battle.tick_hook is not None:
        raise RuntimeError("script engine already attached to this battle (Trigger DSL and ABL are mutually exclusive)")
    battle.tick_hook = engine_tick
