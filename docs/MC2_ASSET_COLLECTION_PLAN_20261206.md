# MC2 官方资产收集计划：D3 资产级视觉消除（T-C 波前置）

日期：2026-12-06 ｜ 上游：[TECH_DEBT_PLAN_20261206.md](TECH_DEBT_PLAN_20261206.md) D3 挂起项 → 本计划解除
资产源：**videogamepreservation/mechcommander2**（GitHub，微软 2011 官方开源的 MC2 完整 Data 树；本地 `~/.pymc2/mc2-assets` 已为 blob:none 部分克隆，origin 就位）

## 1. D3 资产级缺失清单（对照本地 49 文件子集 × 远程全树取证）

| D3 项 | 缺失内容 | 远程资产位置 | 可得性 | 接线波次 |
|---|---|---|---|---|
| **Fall/Hit 机甲动画** | 全机甲族前倒/后倒/损伤变体动画（W9 程序化 90° 倾倒的官方替代） | `Data/TGL/*Fall*.ase` 等 333 个（Anubis/Atlas/Zeus/… 全族 + Dam/DamL1 变体） | ✅ | T-C1 |
| **16 朝向/走跑待机精灵** | 各机甲族 Walk/Run/Stand/WKtoRN 状态机动画（W5 相位烘焙的官方帧源） | `Data/TGL/*.ase` 全集 2947 个 | ✅ | T-C2 |
| **弹坑/烧灼/爆炸贴图** | crater/scorch/burn/explo 系（W9 径向色阶渐变的官方替代） | crater/scorch/burn/explo 匹配 94 个（Data/TGL + Textures） | ✅ | T-C3 |
| **移动光标/标记** | 原版目标点光标族（T-B 程序化角框的官方替代） | cursor/marker 匹配 52 个 | ✅ | T-C4 |
| **水面动画帧** | —— **认知修正（2026-12-06）**：原版水面 = Textures 单帧 + 引擎程序化滚动/着色，与 W9 实现机制同源，**非缺口**；Water_Ocean/Lake/Desert/Stormy 单帧池已入库 | `Data/Textures/Defaults/Water_*.tga`（已在本地） | 已对齐 | 无 |
| 残骸贴图 | A_MechDam.tga 已入库（W9 已消费） | — | 已对齐 | 无 |

## 2. 收集执行（分范围 sparse-checkout，防大爆炸下载）

- 全树 Data/ 体积大；按 T-C 依赖分批拉：
  - **批 A1（本波）**：`Data/TGL/`（机甲动画+贴图主库）+ `Data/Effects/`（爆炸/特效）——sparse-checkout 拉取，体积估算见执行记录
  - **批 A2（按需）**：GUI/TGL/128 建筑贴图、Sound（非 D3 范围，立项目标外不拉）
- 拉取后本地清单落 `Data/` 下 inventory 留痕（本计划 §4 执行记录回写）
- 官方资产零入库 PyMC2 仓库（沿用 W9 硬约束）：仅落 `~/.pymc2/mc2-assets`，PyMC2 经 default_pack_root 消费

## 3. 接线预告（T-C 波，收集完成后立项）

- T-C1 Fall 官方动画：.ase 轨迹解析（W5 相位烘焙管线复用）→ 替换程序化倾倒；缺口：.ase 解析器现仅覆盖走相位子集，需扩 Fall 轨道
- T-C2 朝向帧：2947 ase 全族太大，**按出场机甲族白名单拉**（Madcat/Anubis/Atlas/Zeus/… 战役出场表）——防全量接线膨胀
- T-C3 弹坑贴图：crater 贴图替换径向色阶（半透明叠加口径）
- T-C4 光标：官方 cursor 帧替换角框

## 4. 执行记录

- 2026-12-06：全树取证完成（fetch origin --depth=1 成功；Data/ 全目录树可列）；TGL/Effects 体积估算与批 A1 拉取进行中。

## 5. 变更记录

- 2026-12-06 初版：D3 清单 × 远程可得性取证；水面认知修正；分批收集方案。
