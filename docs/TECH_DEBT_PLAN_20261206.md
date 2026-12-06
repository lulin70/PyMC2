# 技术债消除立项：gap §7.1.1 八条（M4 收官后第一计划）

日期：2026-12-06 ｜ 性质：技术债消除计划（DevSquad 压缩模板：S1 立项评审 → T-A/T-B 分批消除，每批四门禁+截图子门禁）
触发：M4 里程碑通过（3583db7），用户指令「评估后逐一消除」；rust-anything 调研结论：语言迁移工具与复刻正交，不引入。

## 1. 评估矩阵与分批

| 批 | 项 | 内容 | DOD 要点 | 工作量 |
|---|---|---|---|---|
| **T-A 功能闭环** | D4 | pak terrain_type 官方码逆向（道路/水域/森林）——dump mc2_01.pak 地形字段分布，对照官方视觉定枚举；`terrain_rules` 接官方码，程序化回退保持 | 官方 pak 会话：水域 4 帧/森林掩护/道路 ×1.25 全部由官方码驱动；dump 表留痕 | 1 |
| | D7 | RefitService 接库存消费：装备替换扣 inventory、结算战利品入账服务化；C-Bills 账本同路径 | refit 生产路径扣库存断言；测试侧账本口径退役 | 1 |
| | D8 | 名册序列化扩多武器槽：mech_to_dict 增 slots（缺键默认主武器，旧档兼容 W8 先例） | 跨任务副武器延续断言；旧档缺键不炸 | 0.5 |
| **T-B 观感与玩法** | D1 | 移动目的地标记：原版移动箭头语义（程序化箭头/光标），iso 透视缩放（W9 水域先例） | 目检截图 + iso 断言 | 1 |
| | D2 | 残骸终态：名牌/血条移除或灰化（对照原版残骸形态） | W7 destroy 像素钉不破坏（名牌层单独开关） | 0.5 |
| | D6 | 跳跃互斥：跳跃期禁移动/开火（指令路由互斥）；跳跃占位动态（起跳离格/落地占格） | 互斥断言 + occupancy 同帧一致（crater 先例） | 1 |
| | D5 | mission-pak 会话接 briefing 态（数据源 mission fit/objectives 现成） | pak 会话开局简报屏断言 | 0.5 |
| 挂起 | D3 | 程序化近似观感——外部依赖（官方 .ase/水面帧），保持 §7.1.1 留痕 | — | — |

## 2. 依赖与约束

- 沿用硬约束：四门禁、存量 1094 零语义改动、回归钉保护、RNG 注入、面板包组合根装配、全投影覆盖验收（W9 三教训固化为门禁级口径）。
- D4 逆向方法论：pak dump → texture_id/terrain_type 联合分布 → 与官方参照图对照抽样定码；**不确定码宁缺勿错**（错码比空集更伤复刻）。
- T-A 先行（功能正确性 > 观感）；批间四门禁 + 截图子门禁。

## 3. DevSquad 评审（S1，lead PM）

- **architect**：D7 服务化注意 LootService→inventory 与 RefitService 消费的单向数据流（勿引入双向耦合）；D8 缺键默认走 W8 先例。同意。
- **tester**：D4 dump 表须含 tile 抽样断言（非仅枚举常量）；D6 占位动态沿用 crater 同帧一致口径。同意附条件。
- **security**：inventory 序列化白名单校验不放宽（W9 security 条件延续）。同意。
- 共识：通过（100%）。条件项转 DOD。

## 4. 执行跟踪

| 批 | 状态 | 提交 |
|---|---|---|
| T-A | 已完成（2026-12-06：D4 dump 实证不定码留痕 + D7 库存消费/结算入账 + D8 slots 入档；四门禁 1106 passed，截图子门禁零漂移） | 本地批次（未 commit） |
| T-B | 已完成（2026-12-06：D1 目的地角框/箭头光标 + iso 透视缩放 + D2 残骸无标识 + D6 跳跃互斥/占位动态 + D5 pak 会话简报接线；四门禁 1115 passed，截图子门禁 13 张受影响逐张目检） | 本地批次（未 commit） |

D4 收口口径（详见 docs/TECH_DEBT_TA_DUMP_20261206.md）：terrain_type 实证不承载水域/森林/
道路语义——水域官方码 = water 旗标位（已驱动全链）；森林（树 97.3% 落 tt=2）与道路
（13/14/15/16/20 全聚机场铺装岛）无 95%+ 可定码分布，按「宁缺勿错」留 dump 表待人工
视觉对照；`*_TERRAIN_TYPES` 保持空集，补常量即全链生效（U8/U21 已锁优先级）。
D7：RefitService.install_item/remove_item 库存消费（缺件拒绝）；complete_mission 增可选
rng → salvage+reward+loot 单一结算入口（main 组合根已切换）；phase4 测试侧账本退役。
D8：mech_to_dict 增 slots（缺键默认主武器，旧档零迁移）；副武器跨任务/快存快读延续断言。

## 5. 变更记录

- 2026-12-06 初版：八条评估 + 两批立项 + rust-anything 调研结论留痕。
- 2026-12-06 T-A 完成留痕：D4 dump 结论（不定码待人工）+ D7/D8 落点与门禁记录；存量
  1094 零语义改动（phase4 账本改造为语义等价替换 + D8 断言增量），全量 1106 passed。
- 2026-12-06 T-B 完成留痕：D1 移动目的地光标（角框+中心下指箭头程序化近似——MC2
  原版移动指示为目标点光标族、官方帧缺失走 D3 同口径程序化路径；iso 深度缩放沿
  _unit_depth_scale 水域足迹先例，top 恒基准 20px；renderer._draw_move_marker 重写 +
  常量 _MOVE_MARKER_*）；D2 残骸终态无标识（_draw_unit 名牌/血条改 alive-only——击毁
  与 Fall 倒地期同口径；W7 destroy 像素钉采样不含标识层，改动前后
  test_w7_camera_slice + test_p1a 全绿零扰动）；D6 跳跃互斥（fire_at 三态期拒绝零副作用
  + jump_mech 落点撞他机滞空保留格拒绝 + _occupancy_snapshot 滞空期起跳格/落点格整段
  保留防穿越、落地收口帧翻转同帧一致——crater 快照重建先例；Mech 增 jump_start_tile/
  jump_target_tile 派生属性；存读往返：跳跃态不入档 fall 同款，读档三态归 NONE）；D5
  mission-pak 会话简报接线（main 提取 _open_briefing_state 单一入口，pak 会话交互模式
  开局 briefing 三区块 + RETURN/空格确认进战斗，--demo 跳过防阻塞——战役路径同款；
  数据源 = pak 布置敌情 + 敌全灭回退目标，沙盒 c_bills=0）。测试增量 9 例
  （test_tb_tech_debt 5 + test_w9_m3_ground 跳跃互斥 3 + test_p3_mission_pak_slice 会话
  简报 e2e 1），全量 1115 passed。截图子门禁：git checkout -- docs/assets 后重跑
  test_w9_batch_slices + test_w9_phase4_slice，13 张受影响逐张裁剪目检——D1 变化 =
  e1_2/e1_3/e1_4/e1_5/e2_2/e2_3/e2_4（标记形状，diff 均收敛于标记 bbox ~84px）；
  D2 变化 = e3_2（20 残骸名牌带）/e4_2/e4_3/phase4_2/phase4_5/phase4_6（倒地与残骸
  名牌/血条层消失，残骸本体与火焰像素零漂移）。新增目检证据 docs/assets/uat_tb/
  （top/iso 标记截图）。
