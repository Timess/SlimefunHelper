# 战斗核心模块（`InteractExtra` / `CombatExtra` / `TargetSelector` 等）

战斗与放置型光环模块（如 `CrystalAura`、`AnchorAura`、`AttackAura`、`AutoTrap`、`AutoWeb` 等）统一依赖以下模块完成距离判定、目标筛选、实体/方块射线与位置预测。

## 1. `InteractExtra`（战斗放置距离与眼高/邻域基准）

- **位置**：`me.matl114.hacks.modules.interact.InteractExtra`
- **战斗职责**：虽然位于 `interact` 包，但在战斗模块中（水晶放置、重生锚放置、困人方块放置等）负责提供统一且合规的**方块交互距离、Grim 眼高扩展与候选方块邻域**：
  - `isWithinInteractRange(Vec3d pos, BlockPos bp)` / `isWithinInteractRange(pos, bp, range)`：校验玩家在 `pos` 处是否可触及目标方块。
  - `getBlockReachDistance()` / `getBlockReachAttribute()`：获取包含扩展配置的当前方块交互半径。
  - `getCurrentBlocksAround(Vec3d feet)` / `getCurrentInteractBlocksAround(Vec3d feet)`：获取以玩家脚底为原点的候选方块（已按距离排序，可直接用于水晶/锚点位枚举）。
  - `getPotentialEyeHeights()` / `getPotentialEyeHeights(Vec3d playerPos)`：提供站立/鞘翅/游泳等多姿态潜在眼高序列，供 `RayCastCalculator<BlockPos>` 使用。

## 2. `CombatExtra`（攻击距离扩展与武器属性支持）

- **位置**：`me.matl114.hacks.modules.combat.CombatExtra`
- **职责**：提供实体攻击距离计算（含骑乘扩展 `boatAttackRange`、长矛 `ATTACK_RANGE` 组件 `spearReach`、需配合 `ServerFeature.INSTANCE.attributeSwap`）、盾牌格挡预测与攻击冷却解除支持。
- **常用接口**：
  - `getAttackRange()`：当前玩家的实际攻击半径。
  - `getAttackAtTargetRange(Entity entity)`：针对指定目标（考虑自身或目标骑乘状态）的攻击距离。
  - `getAttackRangeAttribute()` / `getMaxedServerAttackRange()`：基础属性距离与服务端最大扩展距离上限。

## 3. `TargetSelector`（目标筛选、攻击射线与好友系统）

- **位置**：`me.matl114.hacks.modules.combat.TargetSelector`
- **职责**：实现 `RayCastCalculator<Entity>`，统一管理目标过滤（生物类型、好友名单/Meteor 好友、队伍、假人检测 `fakePlayerDetect`）、潜在眼高/受击箱计算与最佳目标搜索。
- **常用接口**：
  - **攻击范围与射线**：`getEffectiveBox(Entity)` / `getEffectiveBox(Entity, int ticksLater)`、`isWithinAttackRange(Vec3d pos, Entity)` / `isWithinAttackRange(pos, entity, range)`、`getBestAttackEyePos(...)`、`getEntityRayCast(...)`。
  - **目标筛选与搜索**：`canAttack(Entity)`、`canAttackWithBow(Entity)`、`getAttackableEntities(double nearbyOverride)`、`searchAttackEntity(...)`、`getAimableEntities(...)`、`searchAimableEntity(...)`。
  - **好友与队伍判断**：`isFriend(String playerName)`、`isInFriendList(PlayerEntity)`、`isNotFriendly(Entity)`、`isNotTeamMate(Entity)`。

## 4. `PositionPredict`（实体位置预测器）

- **位置**：`me.matl114.hacks.modules.combat.PositionPredict`
- **职责**：管理实体的多模式运动预测参数与 `Predictor` 实例，供追踪、射箭、长矛与鞘翅追击模块复用。
- **常用字段与方法**：
  - 配置字段：`PositionPredict.INSTANCE.attackPredictArgument`、`flyPredictArgument`、`spearPredictArgument`（`NBTRef<PredictArgument>`）。
  - 预测入口：`PositionPredict.INSTANCE.getPredictor(...)`（或通过 `attackPredictArgument.get().predict(entity)` 计算目标预测位置）。
