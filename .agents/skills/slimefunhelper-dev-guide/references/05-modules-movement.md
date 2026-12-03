# 移动与视角核心模块（`move`）

## 1. `MovementModifier` 与 `LegalMovementManager`

- **位置**：`me.matl114.hacks.utils.entity.LegalMovementManager`（内部接口 `MovementModifier`）
- **接入方式**：功能模块实现 `LegalMovementManager.MovementModifier` 并在构造器中调用 `MovementManager.registerMovementPipeline(this)`（详见 [01-module-framework.md](01-module-framework.md#3-movementmanager-运动修饰管道注册)），管道会在 `ClientPlayerEntity` 生命周期内按 `priority()` **升序**调度（完整 Tick 嵌合点另见 [02-listener-lifecycle.md](02-listener-lifecycle.md#1-以-newtick-对齐的客户端整帧与-tick-执行流)）。
- **`MovementModifier` 优先级常量（越小越先执行）**：
  - `PRIORITY_LOW`（`-100000`，任务/攻击基准）< `PRIORITY_COMMON`（`0`，默认）< `PRIORITY_HIGH`（`100000`）< `PRIORITY_HIGHEST`（`10000000`，如 `RotationManager`）< `PRIORITY_MONITOR`（`Integer.MAX_VALUE - 1`，监控/收尾修正；另有 `Integer.MAX_VALUE` 末尾执行）。
- **`MovementModifier` 单 Tick 回调阶段**：
  1. **`shouldApply(event)`**（默认依次调用 `preTick(event)` $\rightarrow$ `applyPreTickModify(event)` 并返回 `true`）：在 `ClientPlayerEntity.tick()` 头部执行，返回 `true` 则进入本 Tick 激活列表 `currentTickEnableHacks`。
  2. **`applyAfterInputTick(event)`**：在 `KeyboardInput.tick()` 之后执行，可基于 `PlayerInputUtils.of(mc.player)` 改写按键输入。
  3. **`applyBeforeTravelTick(event, moveEvent)` / `applyAfterTravelTick(event, moveEvent)`**：包裹 `PlayerEntity.travel()`（`preTravelTick` 传可取消事件，支持接管/取消原版移动物理）。
  4. **`applyBeforeInputPacketModify(event)` / `applyBeforeMovementPacketModify(event)`**：分别在发送载具/输入包与移动包前触发（传可取消事件）。
  5. **`postModify(event)`**：发送移动包之后对全部已注册 `hacks` 执行（即使未进 `currentTickEnableHacks` 也会回调）。
  6. **`postTick(event, enabledThisTick)`**：在 `PostEntities`（所有实体 Tick 完毕后）触发；返回 `false` 会在本 Tick 末自动从 `hacks` 注销该 modifier（适合一次性或临时修饰器）。
- **`LegalMovementManager` 核心字段**：
  - `playerStatus`（`EntityMovementStatus<ClientPlayerEntity>`）：Tick 入口 `preProgress` 采样保存的原始玩家状态快照（含 `pos`、`yaw`、`pitch`、`onGround`、`vec`、`sprinting` 等）。
  - `moveFix` / `resetRot`（`boolean`）：当前 Tick 是否需要移动方向修正（MoveFix）与 Tick 末视角复原的状态标志。
- **`LegalMovementManager` 热点方法**：
  - `resetPos()`：调用 `playerStatus.restorePos()`，将玩家坐标与水/细雪碰撞标志回滚到本 Tick 入口快照（用于暴击/防卡顿/移动微调恢复位置）。
  - `markForResetRot()`：标记 `resetRot = true`，在 Tick 末 `postTickEntities()` 自动通过 `playerStatus.restoreRotation()` 恢复玩家本地渲染视角。
  - `pushImportantRotation(boolean hasPitch, boolean hasYaw)`：将重要俯仰/偏航记录压入 `importantRotationStatePreserve`（配合 `hasImportantRotation()` 让后续模块感知关键朝向占用）。

## 2. `PlayerStateManager`（服务端同步状态追踪，全项目最高热点）

- **位置**：`me.matl114.hacks.modules.move.PlayerStateManager`
- **职责**：通过监听 C2S/S2C 数据包追踪**服务端当前实际感知到的玩家状态**，以及维护其他玩家的 `PlayerStatus` 和图腾弹出统计。
- **高频热点字段（`PlayerStateManager.INSTANCE.*`）**：
  - **位置与视角**：`lastX`、`lastY`、`lastZ`、`lastYaw`、`lastPitch`、`lastServerSideYaw`、`lastServerSidePitch`、`lastOnGround`、`lastPlayerOnGround`
  - **速度与物理**：`fallDistance`、`lastKnownMovementSpeed`、`lastKnownChangePosMovementSpeed`、`lastKnownRealMovementSpeed`、`lastKnownClientVelocity`、`lastAverageMovementSpeed`、`lastVelocityAffectingPos`、`lastHasGroundSupport`
  - **环境与输入状态**：`lastInWater`、`lastInLava`、`lastInWeb`、`lastSlowByBlock`、`lastInWall`、`lastClimbing`、`lastSprint`、`lastInput`、`lastSelectedSlot`、`lastStartGlidingTick`、`lastServerAttributeContainer`
- **常用方法**：
  - 位置/视角查询与设置：`getLastPosition()`、`isRotationDifferent()` / `isRotationDifferent(pitch, yaw)`、`getLastRotationVector()`、`restoreLastRotation(player)`、`setPlayerYawSafe(player, yaw)`、`setPlayerRotationSafe(entity, vec)`。
  - 疾跑同步：`sendSprintStatus(boolean sprint, boolean vanillaResync)`——仅在与 `lastSprint` 不一致时发包；`vanillaResync = true` 时会在下一拍通过 `PlayerInputManager` 自动还原原版输入状态。
  - 战斗与玩家信息：`getTicksSinceLastAttack()`、`handleMaceSmash()`、`getPlayerStatus(entity)`、`getOrCreatePlayerStatus(entity)`、`getPlayerPopCount(entity)`。
- **使用原则**：凡涉及服务端回传/对齐判定（如射线检测基准视角、疾跑差量、摔落高度、速度参考），优先读取 `PlayerStateManager.INSTANCE`，不要直接假设 `mc.player` 字段已同步至服务端。

## 3. `PlayerInputManager`（定时优先级按键输入覆写）

- **位置**：`me.matl114.hacks.modules.move.PlayerInputManager`
- **职责与当前行为**：实现 `LegalMovementManager.MovementModifier`（`priority = Integer.MIN_VALUE + 1`），**仅负责按键输入覆写（已移除 `pitch` / `yaw` 旋转覆写及 `applyPreTickModify`；视角控制统一交由 `RotationManager`）**。
  - 在 `applyAfterInputTick` 中按 `priority` **升序**遍历 `priorityQueue`（`TimedModifier`）：
    - 当 `Tasks.getTick() > expireTicks` 时自动移除（`startTicks = Tasks.getTick() + startTicks`、`expireTicks = startTicks + ticks`）；
    - 当 `Tasks.getTick() >= startTicks` 时将非空按键字段依次写入 `PlayerInputUtils.of(mc.player)`，最后调用 `input.applyInput(mc.player)`。
- **常用接口**：
  - 构造不可变 `Modifier`：`PlayerInputManager.Modifier.empty(priority).forward(true).jump(true)`（支持 `forward` / `backward` / `left` / `right` / `jump` / `sneak` / `sprint` 共 7 个可空 `Boolean` 字段）。
  - 提交队列：`addInputModifier(modifier)`（默认 `ticks = 1`）、`addInputModifier(modifier, ticks)`、`addInputModifier(modifier, startTicks, ticks)`；快捷方法涵盖 `addForwardModifier`、`addBackwardModifier`、`addLeftModifier`、`addRightModifier`、`addJumpModifier`、`addSneakModifier`、`addSprintModifier`。
- **注意事项**：只希望在**当前 Tick** 生效时传 `ticks = 0`（`expireTicks == Tasks.getTick()`，参考 `AdjustmentSchedular`），传 `ticks = 1`（及无参重载）会同时覆盖本 Tick 与下一 Tick，避免误传导致跨 Tick 残留输入。

## 4. `RotationManager`（统一视角仲裁与转头队列）

- **位置**：`me.matl114.hacks.modules.move.RotationManager`
- **职责**：实现 `LegalMovementManager.MovementModifier`（`priority = PRIORITY_HIGHEST`），作为全局 Tick 内转头仲裁器，合并多模块视角请求、管理 `markForResetRot()` 与 `tryMarkForMoveFix()`，并在 `postModify` 触发回调和冲刷发包队列。
- **常用接口**：
  - 提交请求：
    - `request(RotationRequest)`：建议默认 `priority = Integer.MIN_VALUE` 的强命中请求使用，提交前检查角度冲突，冲突返回 `false`。
    - `push(RotationRequest)`：高于 `Integer.MIN_VALUE` 的兼容请求使用，跳过冲突检测并尽量合并角度。
  - 请求工厂：`ofDirection(...)` / `ofLookDirection(...)`、`ofBlock(Supplier<BlockPos>)`、`ofEntity(Supplier<Entity>)` / `ofEntity(supplier, ticksLater)`、`ofBox(Supplier<Box>)`。
  - 链式配置：`RotationRequestImpl` 支持 `.priority(...)`、`.applyMoveFix(true)`、`.preTick(...)` / `.preTickTask(...)`、`.postTick(...)` / `.postTickTask(...)`。
  - 发包缓冲：`startQueuePacket()` / `flushQueuePackets()`（配合 `PacketManager` 出站缓冲区合并 `INTERACT` 与 `POST_MOVEMENT` 一次性发出以降低网络抖动误判，机制详解见 [09-packet-manager.md](09-packet-manager.md#23-设计理念无轮询批处理store--flush与-packetmanagerschedule-顺序屏障)）。

## 5. `LegacySnapRotManager`（Via 1.20.5 瞬时 Snap 发包视角管理）

- **位置**：`me.matl114.hacks.modules.move.LegacySnapRotManager`
- **底层原理（Via `1.20.5` / Grim `onePointSeventeenDuplicate`）**：
  - 仅在 `ViaFabricPlusHooks.isSupportDupRot()`（协议 $\le 1.20.5/1.20.6$，即 `1.17 <= clientVersion < 1.21`）下成立：当客户端发出同时包含位置与朝向（`PlayerMoveC2SPacket.Full`）、`onGround` 未变且坐标保持在 `PlayerStateManager` 最近同步点 `lastX/lastY/lastZ` 的包（标记 `Cause.LEGACY_SNAP`）时，Grim 会将其识别为 **1.17 Mojang duplicate packet（`lastPacketWasOnePointSeventeenDuplicate = true`）**——既**不会推进位置与 Timer / Tick 计数（`isTickPacket() == false`）**，又会在默认配置（`ignore-duplicate-packet-rotation = false`）下**更新服务端 `player.yaw/pitch`** 并驱动 `handleQueuedPlaces()` 等交互判定。
- **职责**：接入 `MovementManager` 管道（`priority = Integer.MAX_VALUE`），在常规移动包/输入包前通过 `resyncSnap()` 自动补发还原包（`resyncRot()`），并在 `postTick` 处理 `postPitchYaw` 后置延迟副手交互。
- **常用接口**：
  - 立即发包对齐：`snapAt(Vec3d look, boolean force)`、`snapAt(float pitch, float yaw, boolean force)`。
  - 构造对齐包：`createSnapAt(...)`、`createAsSnap(...)`、`sendAsSnap(...)`。
  - 延迟后置对齐与回正：`requestPostRotate(...)`、`resyncSnap()`。

## 6. `MovExtra` / `FloatingUtils` / `ElytraExtra`

- **`MovExtra`**（`me.matl114.hacks.modules.move.MovExtra`）：
  - 背包/鞘翅操作前发包修正：`sendPacketsForInventoryAction()`、`sendSprintPacketsForInventoryAction()`、`sendInputPacketsForInventoryAction()`、`sendPacketsForPreStartFallFlying()`、`sendPacketsForPostStartFallFlying()`。
  - 一般操作在InvExtra中包装好, 如果在非剧烈移动时进行物品栏交互, 则不需要发送额外修正包
- **`FloatingUtils`**（`me.matl114.hacks.modules.move.FloatingUtils`）：
  - **定位**：接入 `MovementManager`（`PRIORITY_MONITOR`），用于**运动暂停、回滚不想要的位移/推挤，实现移动修正、会话等待与状态锁定**（如 `AntiChunkLag`、`Velocity`、`AntiLiquid`、`Criticals`、`PacketMine`、`TravellingControl`、`BaritoneFix` 等）。
  - **标准用法**：调用 `FloatingUtils.INSTANCE.setGrimFloatingTick(true)`（按需配合 `setForceSilent` / `setSendPacketIgnoreRotation` / `setForceOnGroundVia`），其**生效窗口为从当前时刻起的下一次 `sendMovementPacket`（`applyBeforeMovementPacketModify`，`priority = PRIORITY_MONITOR`；因此在该阶段 `priority < PRIORITY_MONITOR` 及更早任意阶段调用均有效）**：
    1. 在 `applyBeforeMovementPacketModify` 拦截原版移动包并调用 `resetPos()` 恢复坐标（按条件决定是否在 `postModify` 补发无位移旋转包 / `LegacySnap`）；
    2. 在 `postTick`（`PostEntities`）再次执行 `playerStatus.restore()` 与 `playerStatus.restoreVelocity()`，连同其他实体碰撞/推挤带来的状态与速度变动一并回滚至 Tick 入口快照，并自动清零本 Tick 临时标志。
- **`ElytraExtra`**（`me.matl114.hacks.modules.move.ElytraExtra`）：
  - **1. 鞘翅会话维持（含服务端取消滑翔 `serverSideCancelFly` 恢复流程）**：
    - **核心状态查询**：
      - `hasPendingFallFlyingReset()`：判断当前是否存在待恢复/重同步的滑翔会话，任一成立即返回 `true`：`isCurrentArmorGliding()`（正在 `armorFly` 事务中）、`hasResetFallFlyingQueue()`（`nextPacketResetFallFlying` 队列仍有未到期 Tick，常由外部如 `Attack` 通过 `requestManualArmorSwapAndResetFallFlying(int)` / `requestManualResetFallFlying(int)` 申请）、`hasPendingUnbreakableStartFallFlying()` 或 `hasPendingBlinkStartFallFlying()`。
      - `isThisTickGlideMovementServerSideGlide()`：返回 `pendingStartFallFlyingTransaction || currentTickStartGlideTransaction`，用于判断本 Tick 客户端滑翔是否处于**服务端刚重新进入/恢复滑翔的同步 Tick**（供 `Attack`、`ElytraBot`、`AntiChunkLag` 及自身发包/反踢逻辑协同）。
      - `canContinueGliding()` 与 `canContinueArmorGliding()`：前者检查通用滑翔环境；后者针对 `armorFly` 支持 `enableLiquidFly`（可选 `enableLiquidFlyOnlyFireworks`）与 `enableOnGroundFly`（结合 `lastHasGroundSupport` 与 `canFireworkControlMotion(0)`，着陆触地时在 `applyPreTickModify` 自动把 `pitch > 0` 抬平至 `0`）。
    - **服务端取消滑翔（`serverSideCancelFly`）拦截与续飞四段流程**：当无鞘翅换甲飞行、耐久切甲或 Blink 等导致服务端下发清除 `VDataFlag.FALL_FLYING_FLAG_INDEX` 的 `EntityTrackerUpdateS2CPacket` 时，依次由以下阶段接管维持不断飞：
      1. **入站包延迟缓冲（`onArmorGlideDelay` / `onArmorGlidePost`）**：监听 `PacketManager.getPacketQueueInEvent()`。启用 `armorGlideMaxDelayTicks` 或 `blinkDelayInBound` 时，若队列头部收到把玩家 `FALL_FLYING_FLAG_INDEX` 置 `false` 的 `EntityTrackerUpdateS2CPacket`（含 `BundleS2CPacket` 内嵌），在允许延迟条件内将 `currentDelayingArmorGlide = true` 阻塞后续非异步入站包，并记录关联的 `CommonPingS2CPacket` 参数（与 `onPacketPing` / `onPacketPong` 协同校验事务），延后服务端停飞与烟花移除包生效；当条件失效、超期、断线/重生、触发图腾或收到队列 flush（`onPacketQueueFlush`）时立即放行队列。
      2. **Metadata 本地保活（`handleEntityDataUpdate`）**：监听 `Listener.getEntityTrackDataUpdate()`。当玩家处于 `isFallFlying()` 且服务端将 `ID_FLAGS` 中的 `FALL_FLYING_FLAG_INDEX` 置 `0` 时，重置耐久计数与超时计时并记录 `pendingStartFallFlyingTransaction = hasPendingFallFlyingReset()`；若为 `true`，当场将 `SerializedEntry` 的 `FALL_FLYING_FLAG_INDEX` 重新置回 `1`，避免客户端本地退飞；若后续收到服务端置 `1` 的同步更新则清除 `pendingStartFallFlyingTransaction`。
      3. **Tick 初重起飞（`applyPreTickModify` & `tryStartFallFlying`）**：在下一 Tick `applyPreTickModify` 消费 `pendingStartFallFlyingTransaction`——优先处理 `handlePendingFallFlyingReset()`（取出 `nextPacketResetFallFlying` 换回鞘翅续飞或放弃清零），随后分支处理 `unbreakable`、`armorFly`（如 `ArmorFlyMode.TICK_3C3U` 需等待 `armorGlideTakeoffIntervalTicks`）与 `elytraBlinkEnable`（可选 `blinkAutoSneakResync` 发送反潜行状态包 + `startOutboundQueue()`，开启 `blinkFreezeWhenWait` 时调用 `FloatingUtils.INSTANCE.setGrimFloatingTick(true)` 原地等待状态重同步）。续飞统一经 `tryStartFallFlying`：按需换上鞘翅（`switchSlotToArmor`）→ `MovTasks.getMovExtra().sendPacketsForPreStartFallFlying()` → 发送 `ClientCommandC2SPacket(START_FALL_FLYING)`（被 `onStartFallFlyingPacket` 捕获置 `currentTickStartGlideTransaction = true`）→ 执行回调（如 `this::flushRockets`）→ `sendPacketsForPostStartFallFlying()`。
      4. **移动包防踢与重同步（`applyBeforeMovementPacketModify`）**：当 `isThisTickGlideMovementServerSideGlide()` 且开启 `antiKick` 时，设置 `ClientPlayerEntityAccess.of(player).setForceSendPacketUpdate(true)` 并配置 `FloatingUtils`（`setSendPacketIgnoreRotation(true)` / `setForceSilent(false)`）确保发包通知服务端重同步；普通 `isCurrentArmorGliding()` Tick 则通过 `setResyncMovementPacketTicks(0)` 维持发包。
    - **三类会话子模式**：
      - **ArmorFly（`armorFly` + `armorMode`）**：`onStartFallFlying` 自动切鞘翅起飞后记入 `postTickSwapWithChestSlot` / `armorGlideTransactionSlot`，在 `postModify` 立刻换回普通胸甲/空位；`onArmorStateTick` 监控异常维持穿鞘翅（非 `TICK_LEGACY` 且关闭 `handControl` 时强行换下）；`endArmorFlyTransaction` 支持按 `closeContinueFly` 续飞或接地 `landAutoClose` / `landAutoSneak` 收尾。`ArmorFlyMode.TICK_3C3U` 额外在 `applyAfterTravelTick` 用 `tempStopFlying` 临时清零本地 `FALL_FLYING_FLAG_INDEX` 并恢复速度，至 `postTick` 再置回 `true`。
      - **Unbreakable（`enableUnbreakableElytra` + `period`）**：`runElytraUnbreakable` 周期换穿可用鞘翅或无备用时 `tryStartFallFlying()`，置 `pendingWaitResyncElytraUnbreakableTransaction = true` 等待重同步（可选 `resetVanilla`）；另配合 `autoMaintain` 在低耐久时切高耐久鞘翅。
      - **Elytra Blink（`elytraBlinkEnable` + `minBlinkTicks` / `maxBlinkTicks`）**：`startOutboundQueue()` 在 `onPacketOutQueue` 缓存非异步 C2S 事务包，超 `maxBlinkTicks` 后在 `postModify` 执行 `flushImmediately()` 并换下鞘翅完成闭环；`onFallFlyingSyncTimeout` 在长期未收到服务端状态包（`timeoutReflight`）时通过 `PlayerInputManager` 短期翻转潜行以触发重同步。
  - **2. 自动重缩放算法（`autoRescale` / `Al` / `ElytraOptimizeUtils`）**：
    - **触发链路与接口**：
      - 在 `applyPreTickModify`（`rocket_boost:`）读取外部 `submitFireworkMotion(ElytraMotion)` 覆写或默认参数构造 `ElytraMotion`，经 `getFireworkMotion()` 通道拦截修改后提交至 `pushAxisLimitRequest` / `pushAxisLimitTask`。
      - 当前提交 `ElytraMotion` 后，会由 `ElytraOptimizeUtils.applyAxisLimit(...)` 基于其计算下一刻的烟花缩放动量值并写入 `setOverridingFireworkVelocity(...)`（若算法生成 `packetToSend` 则在 `travel` 前发包），最终直接覆盖下一刻的鞘翅物理运动。
  - **3. 烟花管理（发射队列 / 实体追踪 / 销毁延迟）**：
    - **延迟队列与发包协调（`delayQueue` / `rocketFlush`）**：
      - **入队拦截**：处于 `hasPendingFallFlyingReset()` 且 `!flushing` 时，`onUseFireworks` 拦截手持烟花 `PlayerInteractItemC2SPacket` 并将单数量副本存入 `delayQueue`（`submitDelay`，会先去重同为烟花的待发项并恢复交互序列号 `NetworkUtils.restoreSequence`）。
      - **发射入口**：`sendCustomUseFireworkPacket` 在存在重置会话时同样入队 `ItemStack.EMPTY`，否则由 `sendUsePacket` 查找主/副手或背包烟花（按 `offHand` 配置临时切换并模拟交互后恢复）发包并通知 `CombatTasks.getBlink().onFireworkUse()`；`launchFirework` 校验 `checkFireworkUseCondition(true)` 后在下一 PreTick 触发发射；起飞自动放烟花由 `onElytraFlightStart`（`flyRocketOnFirstOff` / `ElytraFlight.shouldFlyRocketOnFirstOff()` / `autoTakeOffFireworksFromGround`）配合 `onElytraFlightRocket` 检测到 `START_FALL_FLYING` 时设 `rocketFlush.state(true)` 并入队 `ItemStack.EMPTY`（同时取消疾跑）。
      - **冲刷与包序保护**：`onPreInputEvents` 在无需继续等待重置时检测若 `anyAliveRocket()` 为 `true` 则直接 `clearRockets()`，否则 `flushRockets()`；`tryStartFallFlying` 回调与 `postModify` 中的 `rocketFlush.state(false, ...)` 在 `ViaFabricPlusHooks.isSupportEndTick() && PacketOrderManager.INSTANCE.sprinting` 时通过 `PostManager.INSTANCE.addNextTransactionAction` 延后 `flushRockets()`，避免与疾跑/交互顺序冲突；`flushRockets()` 持 `flushing = true` 按 `PlayerStateManager.lastYaw / lastPitch` 补发，并在 `finally` 通过 `syncSelectedHotbar` 还原快捷栏选中槽。
    - **存活烟花追踪（`recordedWorldFireworkRockets`）**：
      - `onFireworkOwner` 监听 `EntityType.FIREWORK_ROCKET` 的 `ID_FIREWORK_SHOOTER_ID` 元数据更新，在玩家滑翔且发射者为自身时加入集合并更新 `lastFireworkSpawnTime`；
      - `onFireworkRemovePacketPeek`（提前窥视 `EntitiesDestroyS2CPacket`）与 `onFireworkRemove` 调用 `onRemoveFirework` 清理集合，并在最后一枚移除时更新 `lastOneFireworkRemovalTime`；
      - 通过 `anyAliveRocket()`、`getTickSinceLastFirework()`、`getTicksSinceLastFireworkSpawn()` 与 `canFireworkControlMotion(int extraTicks)` 向 `rocket_boost` 与 `LivingEntityMixin` 提供烟花推进窗口判定（默认额外保留 `1` Tick）。
    - **防连发冷却与销毁包延迟（`FireworkTimer` / `fireworksLagDelay`）**：
      - `FireworkTimer timerVanilla` 结合 `fireworkMaxTicks` 与烟花飞行等级 `getRocketLevel`（`1 + flightDuration`），与 `isCurrentWaitingFireworkLaunch()`（联合检查 `SequencedActionManager.isWaitingItemResponse`、`!timerVanilla.canFire()`、`!delayQueue.isEmpty()`）共同控制发射节拍。
      - `onFireworkRemoval`（监听入站排队）：启用 `fireworksLagDelay` 且玩家滑翔中、世界仅剩最后 `1` 枚有效已记录烟花时，若检测到包含该烟花 ID 的 `EntitiesDestroyS2CPacket`（含 `BundleS2CPacket`），则建立 `currentDelayingLock` 阻塞该包及后续非异步入站包，最长持续 `fireworksDelayMS`（默认 `500ms`），遇条件失效、断线/重生、`PLAYER_POSITION` 包、超期或队列刷新立即解除并 `PacketManager.scheduleImmediateFlush()`，用于延长烟花有效推进期。
