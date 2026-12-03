# 服务器核心模块（兼容服务器与反作弊特性）

本类模块主要集中在**兼容目标服务器特性差异与反作弊（AC）机制**上：涵盖服务端机制开关（`ServerFeature`）、反作弊放置/移动/背包/鞘翅修正（`DisablerManager`）、事务节点队列冲刷（`PostManager`）以及同 Tick 发包顺序与动作标志追踪（`PacketOrderManager`）。

## 1. `ServerFeature`（服务端特性开关）

- **位置**：`me.matl114.hacks.modules.task.ServerFeature`
- **职责**：集中适配服务端在装备属性刷新与攻击冷却重置上的版本/核心实现差异，核心围绕 Paper `GlobalConfiguration.get().unsupportedSettings.updateEquipmentOnPlayerActions` 所引入的行为分化：

### 1.1 服务端底层行为背景（Paper `updateEquipmentOnPlayerActions`）
- **原版 / `updateEquipmentOnPlayerActions = false`**：
  - 服务端仅在实体 `tick()` 中调用一次 `LivingEntity.detectEquipmentUpdates()`；处理切手/点击/动作包期间不会立刻刷新属性修饰符，也不会在发包瞬间重置攻击蓄力。
- **Paper 默认开启 `updateEquipmentOnPlayerActions = true`**（`Paper - Force update attributes.`）：
  - `ServerGamePacketListenerImpl` 在几乎所有玩家动作包（切快捷栏 `handleSetCarriedItem`、容器点击 `handleContainerClick` / `handleContainerButtonClick` / `handleSetCreativeModeSlot`、副手交换/丢弃/松开使用/开始停止破坏 `handlePlayerAction`、方块交互 `handleUseItemOn`、拾取 `handlePickItemFromEntity`、`onAttack`）处理后**立即调用 `this.player.detectEquipmentUpdates()`**：
    1. **属性实时重算**：手持物对应的 `AttributeModifier`（攻击力、攻速、挖掘效率等）在发包瞬间立刻切换，不再保留原手属性；
    2. **换手立即重置蓄力（Attack Strength Reset）**：Paper 重写的 `Player.detectEquipmentUpdates()` 在检测到 `!ItemStack.isSameItem(lastItemInMainHand, mainHandItem)` 时**立刻调用 `resetAttackStrengthTicker()`**（同步清零 `attackStrengthTicker` 与 `itemSwapTicker`）。

### 1.2 核心字段语义与模块联动
- **`ServerFeature.INSTANCE.attributeSwap`**（`server-features.attribute-swap`）：
  - **含义**：标识服务端是否允许**同 Tick 鬼手切换时沿用既有属性快照（Attribute Swap）**（适用于 `< 1.21.2` 或未开启 `updateEquipmentOnPlayerActions` 的服务端；在 `updateEquipmentOnPlayerActions = true` 的 Paper 上应关闭）。
  - **开启（`true`）**：`DamageUtils.getAttackDamageAttribute` / `getAttackProgress`、`WorldUtils.getPlayerBlockBreakingSpeedWithCanMineMultiply` 直接读取 `PlayerStatus.getAttribute()` 的缓存快照计算数值；`MineExtra.finishMineGhostHand` 会将工具还原推迟到下一 Tick（`pushNextTickPostTickGhostHandCallback`）。
  - **关闭（`false`）**：按新物品实时通过 `AttributeUtils.getAttributeWith(...)` 计算伤害与挖掘速度；`ClientPlayerInteractionManagerMixin.fastBreakGhostHand` 也会在即时破坏判定前主动调用 `AttributeUtils.updateAttribute(player)`。
- **`ServerFeature.INSTANCE.attackStrengthUpdateWithHand`**（`server-features.attack-strength-update-with-hand`，即 **attackStrengthReset**）：
  - **含义**：标识服务端是否在动作包触发 `detectEquipmentUpdates()` 且主手更换不同物品时**立刻重置攻击蓄力**（对应 Paper `updateEquipmentOnPlayerActions = true` 及高版本服务端行为）。
  - **联动效果**：
    - `PlayerStateManager.detectEquipmentChanges()` 在发包换手且 `!ItemStack.areItemsEqual(stack, lastItemInMainHand)` 时立即将 `lastAttackStrengthResetTick` 刷新为当前 Tick，确保 `getTicksSinceLastAttack()` 准确反映服务端被清零后的蓄力；
    - `Attack` 会自动关闭导致换手清空冷却的自动切武器（`invSwap = autoSwap && !attackStrengthUpdateWithHand`），并在 `maySwitchSprintCriticalItem` 中限制切物范围，避免因切武器导致本次攻击变为低伤未蓄力打击。
- **`ServerFeature.INSTANCE.trackClientAttrUpdate`**（`server-features.track-client-attr-update`）：
  - 在 `!attributeSwap` 时生效：`PlayerStateManager.detectEquipmentChanges()` 于切快捷栏、点击槽位、副手交换/丢弃/松开使用物品后立即调用 `AttributeUtils.updateAttribute(mc.player)`，保持客户端属性与 Paper 服务端 `detectEquipmentUpdates()` 实时对齐。

## 2. `DisablerManager`（反作弊兼容性与 Grim 机制对应）

- **位置**：`me.matl114.hacks.modules.task.DisablerManager`
- **职责**：实现 `LegalMovementManager.MovementModifier`（`priority = Integer.MAX_VALUE`），针对 `SupportAC`（`NONE` / `GRIM` / `MATRIX`，由 `ModulePreset` 联动加载）集中管理放置/破坏队列冲刷、Grim 相机实体特性、背包操作/同 Tick 发包顺序与高版本鞘翅起飞修复。

### 2.1 Grim 放置/破坏队列：`CheckManagerListener.handleQueuedPlaces`
- **Grim 原理**：`CheckManagerListener` 在收到 `PLAYER_BLOCK_PLACEMENT` / `USE_ITEM` 并通过 `onBlockPlace` 校验后，**不会立即写入 `compensatedWorld`**，而是先压入 `player.placeUseItemPackets` 队列；直到下一发 Flying 移动包到来调用 `handleQueuedPlaces(...)` 才真正更新补偿世界中的方块（且在 `(now - lastBlockPlaceUseItem < 15 || < 1.9) && hasLook` 时沿用该 Flying 包视角）。若旧放置还在队列里未落地，紧随其后的连续放置或立即挖掘就会因补偿世界仍是空气而误判 `AirLiquidPlace` / `AirLiquidBreak`。
- **模块对应实现**：
  - 维护 `hasAnyPlaceActionGrimQueue`：收到 `PlayerInteractBlockC2SPacket` 置 `true`；在 `onFlying`（移动包）、`onPingPong`（`(short) id == id` 的 Grim Transaction Pong）或 `onGhostHandSwap`（切快捷栏）时置 `false`。
  - **队列冲刷 `flushACPlaceQueue()` / `flushACPlaceBreakQueue()`（`flushACPlaceQueue0()`）**：
    - 在支持重复旋转包（`ViaFabricPlusHooks.isSupportDupRot()`，即 `< 1.9`）时调用 `LegacySnapRotManager.INSTANCE.snapAt(...)` 发一次携带当前朝向的 Flying 包直接触发 `handleQueuedPlaces()`；
    - 高版本（`1.9+`）不能随意插发重复旋转包时，发送两次连续 `UpdateSelectedSlotC2SPacket`（切到相邻格再切回）触发 Grim 状态同步。
  - **自动冲刷点**：`onPlace`（连续放置前，受 `autoFlushPlaceQueue` 控制）、`onBreakAction`（`START_DESTROY_BLOCK` / `STOP_DESTROY_BLOCK` 前，受 `autoFlushPlaceBreakQueue` 控制）与 `onGhostHandSwapBack`（鬼手点击切槽前，仅 `isSupportDupRot()` 下执行，避免破坏高版本后置旋转检测）。
  - **`grimMultiplaceFix`**：在 `ViaFabricPlusHooks.isSupportEndTick()`（`1.21.2+`）且同一 Tick 内向不同坐标/朝向/点击点连续放置时，通过 `PacketManager.schedulePostScheduleCallback` 补发一次 `PlayerInteractBlockC2SPacket` 适配多放置判定。
  - **常用判定接口**：`isMultiPlaceCheckDisabled()`、`isMultiRotPlaceCheckDisabled(boolean methodCanMultiRot)`、`isGrimMultiPlaceDisabled()`、`setACPlaceQueue(boolean)`、`flushACPlaceQueue()`、`flushACPlaceBreakQueue()`。

### 2.2 `CompensatedCameraEntity.isSelf()` 与 `grimSelfCheck`
- **Grim 原理**：Grim 的 `FarPlace`、`MultiPlace`、`RotationPlace`、`FarBreak`、`MultiBreak`、`RotationBreak`、`MultiInteractA/B`、`PacketOrderI/M/N/Processor` 等大量检测会在 `!player.cameraEntity.isSelf()` 时直接 `return` 跳过；旧版 Grim（新版 GrimV3 已修复）在收到 `RESPAWN` 后若未把 `CompensatedCameraEntity.entities` 同步归位到新的 `compensatedEntities.self`，会导致 `isSelf()` 持续为 `false`。
- **模块对应实现**：监听 `PlayerRespawnS2CPacket`（`onRespawn()`）置 `grimSelfCheckDisabler = true`（断线 `onDisconnect()` 清零）；开启 `grimSelfCheck` 后，`isGrimSelfCheckDisabled()` 与 `isRotationPlaceCheckDisabled()` 返回 `true`，允许在单 Tick 内执行多视角放置并重置 `hasPlaceThisTick = false`。

### 2.3 背包点击移动限制：`MultiActionsC`
- **Grim 原理**：`MultiActionsC` 在收到 `CLICK_WINDOW`（且 `!player.serverOpenedInventoryThisTick`）时检测玩家是否处于移动/加速状态：一旦 `isSprinting`（非陆上游泳）、`isSneaking`（`< 1.15` 或 `>= 1.21.9`）或 `1.21.2+` 下 `knownInput.moving()` 为真，即触发拦截并取消点击包。
- **模块对应实现**：提供 `isInventoryWalkFix()`（`inventoryWalkFix`）与 `isInventorySprintFix()`（`inventorySprintFix`），供 `InvExtra` / `MovExtra` 在发 `ClickSlot` 前压制 `PlayerInputC2SPacket` 移动/疾跑/潜行状态并同步停跑。

### 2.4 同 Tick 动作发包顺序：`PacketOrderF` 与 `duplicatedSprintFix`
- **Grim 原理**：`PacketOrderF` 检测在 `player.packetOrderProcessor.isSprinting() || isSneaking()`（即当前 Tick 刚发出 `START_SPRINTING` / `STOP_SPRINTING` 或潜行命令之后）又发送交互、攻击、旁观、放置、使用、选物、挖掘、开背包等动作包时的非法顺序，非跳过 Tick 场景会直接取消包。
- **模块对应实现**：
  - 监听 `ClientCommandC2SPacket`（`START_SPRINTING` / `STOP_SPRINTING`）记录 `hasAnySprintPacketAlreadyOrPending = true`（直至发出非 `SET_BACK`/`LEGACY_SNAP` 的 `PlayerMoveC2SPacket` 或 `onTick` 清零）；
  - 开启 `duplicatedSprintFix` 时在 `applyAfterInputTick` 中锁定当 Tick 疾跑输入与 `PlayerStateManager.INSTANCE.lastSprint` 一致，防止单 Tick 内重复或反复切疾跑包撞上交互动作引发 `PacketOrderF`。

### 2.5 高版本鞘翅起飞校验：`ElytraB`
- **Grim 原理**：在 `player.supportsEndTickPreVia()`（`1.21.2+`）下生效：`ElytraB` 检查 `ENTITY_ACTION: START_FLYING_WITH_ELYTRA`——若发出起飞包时 `knownInput.jump()` 仍为 `true`（按着跳没松开，`no release`），或本 Tick 直到更新包前一直没出现过合法跳跃状态（`no jump`），会立刻取消起飞包、`resyncGlidingState()` 并执行 Setback 回拉。
- **模块对应实现**：提供 `isElytraInputFix()`（`elytraInputFix`）与 `isGrimBadPacketsFix()`（`grimBadPacketsFix`），供 `ElytraExtra`、`ElytraFlight`、`ElytraJump` 在高版本起飞前构造“先按跳 $\rightarrow$ 再松跳（`jump = false`）”的输入序列并协调交互发包顺序，避免触发 `ElytraB` 与 `BadPackets` 回拉。

## 3. `PostManager`（Grim Transaction / Pong 事务边界对齐队列）

- **位置**：`me.matl114.hacks.modules.task.PostManager`
- **职责**：基于 Grim 的 **Transaction（Ping / Pong）延迟补偿同步体系**，在下一个合法事务确认点（或兜底到下一拍 `PreTick`）统一执行挂载的回调，用于精确对齐客户端影子状态与服务端事务边界。

### 3.1 Grim Transaction 体系原理（参考 Grim `GrimPlayer` / `PacketPingListener` 与 `grim-reach-transaction-order-analysis.md`）
- **事务流机制**：Grim 通过 `GrimPlayer.sendTransaction()` 在 Play 阶段发送负数 `short` 序号（`[-32767, 0]`）的 `CommonPingS2CPacket`（1.17+，旧版为 `WINDOW_CONFIRMATION`），并把状态切换任务（如实体移动插值、Velocity 前后 Sandwich、相机实体切换等）登记到 `LatencyUtils.addRealTimeTask(id, task)`。
- **常见发送时机**：Tick-End（启用 `end-tick` hook 时）、实体移动波 Pre-Wave 与同实体的重复移动拆分（`EntityMovementTransaction` 绑定相邻的 `N` 和 `N+1`：确认 `N` 开启新插值目标、确认 `N+1` 清除旧插值盒 `oldPacketLocation`）、击退/爆炸 Velocity Sandwich（前后各一发），以及切游戏模式/重生/元数据同步。
- **Pong 推进边界**：客户端主线程处理 `CommonPingS2CPacket` 后会立刻回发同 `id` 的 `CommonPongC2SPacket`；Grim 在 `PacketPingListener.onReceiveTransaction` 校验 `id == (short) id && id <= 0` 后推进 `lastTransactionReceived` 并触发 `LatencyUtils.handleNettySyncTransaction()` 运行对应窗口的实时任务。

### 3.2 `PostManager` 实现与常用接口
- **校验与双重触发点**：
  - 监听 `PacketPoint` 入站 `CommonPingS2CPacket` 累计 `peekPingRequest`，并在主线程 `PacketPostHandlePoint`（客户端已处理 Ping 并回发 Pong 后）校验合法 Grim 事务号：`0`、`-64..-1`，或 `isTransactionId(id)`（要求 `id in [-32767, 0]` 且相对上一事务的 15 位循环递减步长 `gap in [1, 16]`，过滤服务器/第三方正数或非 Grim 自定义 Ping 包）。
  - 命中有效事务或到达下一拍 `onPreTick()` 时，立即按 FIFO 冲刷并清空 `queuePackets`。
- **入口 API**：
  - `PostManager.INSTANCE.addNextTransactionAction(Consumer<ClientPlayNetworkHandler> packet)`：将回调推迟到“下一次 Grim 事务确认后（Pong 发出时）”或“下一拍 `PreTick`（兜底）”执行。
- **四大典型业务场景**：
  - **`CombatExtra`**（实体插值窗口收敛）：在收到实体相对/旋转移动更新并保留 `oldPacketLocation` 时，调用 `addNextTransactionAction(ch -> oldPacketLocation = null)`，与 Grim `EntityMovementTransaction` 在下一个 transaction 确认后清掉旧盒保持同步。
  - **`PlayerStateManager`**（Velocity 同步对齐）：收到击退/爆炸速度包后通过 `addNextTransactionAction` 在下一次事务边界再更新 `lastKnownClientVelocity`。
  - **`InvExtra`**（延迟同步快捷栏）：鬼手后通过 `addNextTransactionAction` 同步 `syncSelectedHotbar`，确保选格包落在下一事务点而非与当前 Tick 动作冲突。
  - **`ElytraExtra`**（规避 `PacketOrderF`）：在 `1.21.2+` 且本 Tick `PacketOrderManager.INSTANCE.sprinting` 为 `true` 时，用 `addNextTransactionAction` 把发射烟花推迟到下一事务点 / `PreTick`，避免同 Tick 先疾跑后交互被判违规。

## 4. `PacketOrderManager`（Grim `PacketOrderProcessor` 客户端镜像）

- **位置**：`me.matl114.hacks.modules.task.PacketOrderManager`
- **对应 Grim 机制（`PacketOrderProcessor` + `GrimProcessor.isTickPacket`）**：
  - Grim 在 `PacketOrderProcessor` 中按客户端收包顺序累加当前 Tick 窗口的动作标志（供 `PacketOrderA`–`PacketOrderL` 检测“同一 Tick 内动作先后顺序是否冲突”，如 `PacketOrderF` 禁止疾跑/潜行后接交互/放置/使用/挖掘，`PacketOrderE` / `G` / `I` 等检测多动作冲突），并在 **`GrimProcessor.isTickPacket(packetType)`** 触发时全部清零（即非传送/非 1.17 重复包的 Flying 移动包，或 `1.21.2+` 未发移动包时的 `CLIENT_TICK_END`）。
- **客户端镜像实现**：
  - 以最低优先级（`Integer.MAX_VALUE`）监听 `PacketPoint` 出站 C2S 包，确保只记录实际未取消发出的包：
    - `PlayerInteractEntityC2SPacket` $\rightarrow$ `attacking` / `interacting`
    - `PlayerInteractBlockC2SPacket` $\rightarrow$ `placing`
    - `PlayerActionC2SPacket` $\rightarrow$ `swapping`（`SWAP_ITEM_WITH_OFFHAND`）、`dropping`（`DROP_ITEM` / `DROP_ALL_ITEMS`）、`releasing`（`RELEASE_USE_ITEM`）、`digging`（`START_DESTROY_BLOCK` / `ABORT_DESTROY_BLOCK` / `STOP_DESTROY_BLOCK`）
    - `ClientCommandC2SPacket` $\rightarrow$ `sprinting`（`!mc.player.hasVehicle()` 下的 `START_SPRINTING` / `STOP_SPRINTING`）、`startingToGlide`（`START_FALL_FLYING`）
    - （另留有 `using` 字段一并在重置时清零）
  - **对齐 `isTickPacket` 的双清零时机**：
    1. 发送 `PlayerMoveC2SPacket` 时标记 `lastTickMove = true`，当 `Cause` 非 `SET_BACK` 且非 `LEGACY_SNAP` 时立即调用 `onTick()` 清零全部标志（对应 Flying 清零）；
    2. 在 `PostGameTick`（`onTickEnd()`）时若 `!lastTickMove` 且 `ViaFabricPlusHooks.isSupportEndTick()`（`1.21.2+`）同样调用 `onTick()` 清零（对应 Grim `CLIENT_TICK_END` 兜底清零）。
- **典型用法**：如 `ElytraExtra`（`L2350`）在 `ViaFabricPlusHooks.isSupportEndTick() && PacketOrderManager.INSTANCE.sprinting` 为 `true` 时，自动将烟花 `flushRockets()` 挂载到 `PostManager.INSTANCE.addNextTransactionAction(...)` 推迟至下一事务/Tick 发出，避免同 Tick 疾跑与使用冲突触发 `PacketOrderF`。
