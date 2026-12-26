# P0 Oracle 门禁波发现报告 —— 2026-12-26

> 波：P0-W1 原版数值快照门禁 + P0-W2 公式差分 harness（方案
> .trae/documents/pymc2_mac_replication_roadmap_20261226.md）。
> 依据：~/.pymc2/mc2-assets（Shared Source 2006：Data/Objects/*.csv + Code/mech.cpp）。
> 规范：ASD-STE100；官方资产/源码零入库（产物 = 派生数值快照）。

## §1 交付物

| 项 | 文件 | 内容 |
|---|---|---|
| W1 提取器 | scripts/extract_units_baseline.py | Data/Objects/*.csv 34 单位表直读（底盘/装甲 8 部位/武器行） |
| W1 基线 | tests/data/units_baseline.json | 34 单位快照入库（weapons = 全 Variant 累计） |
| W1 钉测 | tests/unit/test_units_baseline.py 8 例 | 速度换算链绑定（49×1.5 ≈ 23×3.2=73.6）、谱系钉测、篡改拦截实证 |
| W2 提取器 | scripts/extract_oracle_tables.py | heat.csv 全表 31 行 + compbas 武器主表 37 行 + mech.cpp 部位命中表 12×11/状态产热/热常量 |
| W2 oracle | tests/data/oracle_tables.json | 三源快照入库 |
| W2 钉测 | tests/unit/test_formula_oracle.py 20 例 | 表快照钉测 + 数据自洽（单位武器名 ⊆ 主表名全遍历）+ 偏差清单钉住 |
| 偏差清单 | tests/data/replication_deviation_manifest.json | 8 条已知偏差（target_wave R12） |

## §2 直源考证新发现（本轮新增实证）

1. **官方热模型全貌**（heat.csv + mech.cpp:386-463）：量纲 0-30；heat14 起 %Shutdown
   爬坡（30 → 100%）；heat19 起弹药殉爆 0.8-5.8%；Fire Weapon Mod 6→81% 渐进开火
   抑制；Move Mod 3→180% 渐进机动惩罚；heat15 起驾驶员热伤。另有 BodyStateHeat
   移动状态产热（walk 0.15/run 0.3/jump 0.75 @ HeatCheckFrequency 10s）。
2. **官方部位命中表**（mech.cpp:401-414 MechHitLocationTable）：12 弹着弧 × 11 部位
   （含后甲三列），均匀弧向聚合：腿部最高（LL/RL 各 15.8%）、Head 8.3%、躯干 7-8%
   ——弧向相关，非固定权重。
3. **官方武器数值双层**：单位 CSV 载装层（Clan ER Large Laser heat 10/伤 6）vs
   compbas.csv 主表层（heat 12/伤 4）——两层数值不同，数据直读时需裁决取层。

## §3 与现有实现的偏差（8 条，manifest 钉住，R12 收口）

| # | id | 官方 | 现实现 |
|---|---|---|---|
| 1 | heat-scale | 量纲 0-30，30 即 100% 停机 | MAX_HEAT=100 钳制、100 才停机 2s |
| 2 | heat-move-mod | Move Mod 3→180% 渐进 | 未实现（仅部位损伤派生机动惩罚） |
| 3 | heat-fire-mod | Fire Mod 6→81% 渐进 | 恒阈值 80 × 0.7 |
| 4 | heat-ammo-explosion | 19 起 0.8-5.8% 殉爆 | 未实现 |
| 5 | heat-injuries | 15 起 1→2 热伤 | 未实现 |
| 6 | hit-location-weights | 12 弧 × 11 部位弧向相关 | 固定 8 部位权重（CT .25 居首），无弧向/后甲 |
| 7 | body-state-heat | 移动/跳跃状态产热 | 仅武器产热 |
| 8 | weapon-dual-layer | 双层武器数值 | 域模型手工标定（ppc/mlaser 常量），未接任一层 |

结论：这 8 条即「为什么还有这么多差距」在玩法层的具体化；R12 语义对齐波按
manifest 逐条收口（建议序：heat-scale → fire-mod → hit-location → body-state-heat
→ move-mod → ammo/injuries → 武器双层直读）。

## §4 门禁效果

- 篡改拦截实证：MOVE_SPEED_PX_S 49→96 后 test_units_baseline 立红（还原复绿）。
- 后续任何官方数据再提取失配、常量漂移、偏差清单无声改动均 CI 拦截。

## 变更记录

* 2026-12-26 初版：P0 两波收口记录 + 官方热/命中/武器双层新发现 + 8 条偏差清单。
