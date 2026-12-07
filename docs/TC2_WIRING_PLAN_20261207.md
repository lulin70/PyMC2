# T-C2 接线计划：官方朝向/走跑待机精灵（16 桶帧源官方化）

日期：2026-12-07 ｜ 上游：[MC2_ASSET_COLLECTION_PLAN_20261206.md](MC2_ASSET_COLLECTION_PLAN_20261206.md) §3 T-C2 行
性质：接线波次（DevSquad 压缩模板 S1-S6）；结论先行——**管线已通，T-C2 实际范围 = 实证 + 消卡顿 + 目检收口**

## 1. S1 实证基线（2026-12-07 取证）

- **命中链已通**（W5/P4 铺设，资产到位后自动生效）：
  `unit.id` → `CHASSIS_SPRITE_NAMES`（px-01→madcat / px-02→thor / px→madcat / ex→urbanmech）→
  `_sprite_name_candidates` → `Data/TGL/<stem>.ase`（静态 16 桶）+ `<stem>walk.ase`（8 相位 × 16 朝向预烘焙）。
- **探针实测**（SDL dummy，mc2-assets 全量源）：madcat 静态朝向帧 64×64（首 bake 209ms）；
  walk 相位帧 64×64（首 bake 205ms）；`_walk_stems_baked = {'madcatwalk'}`。
- **资产覆盖**：madcat/thor/urbanmech 全齐（各 30-33 文件，含 Fall/Hit/Getup 变体）；
  TGL 本地 4835/7638（codeload 归档补全进行中，缺口为 Missions/次要家族，不阻塞本波）。
- **renderer 分支**（renderer.py L1876-1910）：移动 → `scaled_mech_walk_sprite`；
  静止 → `scaled_mech_heading_sprite`；均 None → 静态卡回退（程序化路径，恒等保留）。

## 2. 真实缺口（S1 需求，FR 列表）

| # | 缺口 | 验收标准（DOD） |
|---|------|----------------|
| FR-1 | **lazy bake 卡顿**：首次渲染新族官方帧阻塞 ~200ms（≫33ms 帧预算，战斗首帧可感知停顿） | 白名单族战前预热后，I7 口径 40 单位首帧 ≤33ms |
| FR-2 | 官方帧双投影目检缺失：现有 uat_w9 截图摄于资产贫乏期，观感证据过时 | uat_tc2/ ≥4 张（top/iso × 移动/静止）逐张目检 |
| FR-3 | 全桶完整性未断言：nearest_heading_frame 缺桶环形回退可能掩盖部分 bake 残缺 | madcat/thor/urbanmech 3 stem bake 后 16 桶 × 8 相位无缺桶 |
| FR-4 | 回归口径：W5/W7/W9 像素钉在官方帧生效后是否零扰动需复测 | 全量 pytest 绿 + 静止恒等（U25）/16 桶均匀（U24）显式复测留痕 |
| FR-5 | stem 上限决策：白名单 3 族 < ASE_WALK_MAX_STEMS=8 | 决策留痕：保持 8 不动；战役新增族入映射表时复核 |

## 3. S2 设计要点

- **预热 API**：`MC2AssetPack.preload_mech_frames(kinds)`（新增）——对白名单 kind 逐一触发
  `scaled_mech_heading_sprite` + `scaled_mech_walk_sprite`（heading=0, phase=0 即完成 bake，后续全走缓存）。
- **预热位置**：组合根 `create_game` / `_quickload` 战斗初始化处（一次同步预热 ≈0.4-1.2s，不进帧循环）。
- **不引入后台线程**（W9 硬约束：确定性渲染）；资产缺失环境预热恒 None，零副作用。
- **回退链不动**：`scaled_mech_walk_sprite`/`scaled_mech_heading_sprite` 签名与负缓存语义不变；
  程序化静态卡路径恒等保留（资产缺失环境输出不变）。

## 4. S3 测试计划

- 单测：preload_mech_frames 预热后首调用 ≤1ms（缓存命中）；资产缺失环境预热不炸（恒 None）；
  3 stem 全桶完整性断言（FR-3）。
- 集成：create_game 后 40 单位首帧 I7 口径复测（FR-1）。
- E2E：uat_tc2/ ≥4 张（top 移动 / iso 移动 / top 静止 / iso 静止）+ 逐张目检（FR-2）。
- 回归：全量 pytest；W5 静止恒等钉 / W7 iso 钉 / W9 像素钉显式复测（FR-4）。

## 5. 执行记录（S4-S6 回写）

- **S4 实现**：`MC2AssetPack.preload_mech_frames(kinds, size_px)`（逐 kind 触发静态+walk 全量
  bake，缺失路径零副作用）+ `Renderer.preload_mech_frames` 委托（无包零操作）+ 组合根接线
  （create_game 无条件调用；_quickload 读档增援族同惯例预热）。单测 6 例
  （tests/unit/test_tc2_preload.py：缓存命中 <5ms / 全矩阵命中 / 缺失 noop / Renderer 委托双态 /
  真资产 FR-3 全桶完整性 skipif）。四门禁全绿 1121 passed（=1115+6），W5/W7/W9 像素钉零扰动。
- **S5 验收**：E2E 5 例全绿（tests/e2e/test_tc2_wiring.py，真实包 = 生产 _load_asset_pack 同源；
  40 单位首帧 ≤33ms 断言通过 + madcatwalk/thorwalk bake 落位断言）。
  **目检抓到 2 缺陷并修复**（再次印证断言≠复刻）：
  ① **walk 帧灰色无细节**：walk bake 贴图键 `madcatwalkrgb` 不存在且无回退 → 静态帧有贴图
  而 walk 帧纯材质灰块。修复：贴图键回退基础 stem（`madcatwalk` → `madcatrgb`，与静态帧同源）。
  ② **iso 构局不入镜**：px-01 tile 西置在 cam(0,0) 东半带视界外。修复：iso 用例东移
  （(16,9)/(23,9)，W9 E4 先例）。复目检 4 张（top/iso × 移动/静止）全过：
  官方纹理细节/迈步姿态/脚影/名牌血条/面板 HUD 全部符合。
- **S6 收口**：commit cc8c127 推送 + [CI run 47735517316](https://github.com/lulin70/PyMC2/actions/runs/47735517316) 绿灯（57s）——T-C2 收口门通过。

## 6. 变更记录

- 2026-12-07 初版：S1 实证推翻「从零接线」预估——命中链已通，范围收窄为预热消卡顿 + 目检收口。
- 2026-12-07 S5：目检缺陷 2 项修复（walk 贴图基础 stem 回退 / iso 构局东移）；§5 执行记录回写。
