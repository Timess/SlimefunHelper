# `PacketManager` 双队列（In / Out Queue）与延迟收发机制

- **核心类**：`me.matl114.events.PacketManager`、`me.matl114.events.packets.PacketStorage`（`PacketStorageRecvImpl` / `PacketStorageSendImpl`）
- **职责**：在 **Netty EventLoop** 层拦截并暂存 Play 阶段的 S2C 入站包（`packetQueueIn`）与 C2S 出站包（`packetQueueOut`），支撑 `Blink`、`BackTrack`、`FakeLag`、`TransactionBlocker`、`PositionPredict` 等网络延迟/重排模块，并统一处理断线/切世界清理与发包后调度回调。

> 完整网络收发顺序与线程边界另见 [02-listener-lifecycle.md](02-listener-lifecycle.md#2-网络线程netty-eventloop与-packetmanager-队列生命周期)。

---

## 1. 入站队列：`packetQueueIn` 与 `packetQueueInEvent`

### 1.1 入队拦截流程
- **注入点**：`ClientConnection.channelRead0` 头部（`order = -999`，运行在 **Netty EventLoop**）调用 `PacketManager.handleQueueInPacket(packet, conn)`。
- **判定条件**：
  1. 若 `startFlushIn == true`（正在冲刷队列本身），直接放行以免重入；
  2. 执行 `checkImmediatelyFlush()`（若先前被标记了 `immediatelyFlush`，立即冲刷旧包）；
  3. 仅在 `ClientPlayPacketListener`（Play 阶段）下触发可取消事件 `PacketManager.getPacketQueueInEvent()`（上下文为 `PacketStorage.Recv`，额外参数 `(ClientConnection connection, boolean isNewPacket)`，首次入站为 `true`）；
  4. 若监听者调用 `event.cancel()`：`PacketManager.handleQueueIn(...)` 将包封装为 `PacketStorageRecvImpl(packet, timestampMS, connection)` 压入 `packetQueueIn`，并在 Mixin 取消原版 `channelRead0` 流程。

### 1.2 自动重检与冲刷（`ScheduleService` + `scheduleImmediateFlush()`）
- **周期重检**：静态块通过 `ScheduleService.launchAsyncRepeatTask(PacketManager::flushInEveryMs, 1, 1)` 每 `1ms` 检查一次：当 `mc.player != null && mc.world != null && !packetQueueIn.isEmpty()` 时，调度 `flushInBoundInternal(false)` 到 **Netty EventLoop** 执行。
- **重检逻辑**：置 `startFlushIn = true`，取出旧队列逐包再次分发 `packetQueueInEvent`（此时 `isNewPacket = false`）：
  - 仍被 `cancel()`（如尚未达到延迟阈值）$\rightarrow$ 放回新的 `packetQueueIn` 继续缓存；
  - 未被取消 $\rightarrow$ 调用 `storage.handle()`（内部调用 `ClientConnectionAccess.of(connection).handlePacket(packet)`，交给后续接收管线与 `packetApplyBatcher`）。
- **立即中断当前轮询并重新轮询**：当模块在轮询中途变更延迟状态时，调用 `PacketManager.scheduleImmediateFlush()`（置 `immediatelyFlush = true`，使当前 `flushInBoundInternal` 剩余遍历立即跳过事件分发与 `handle()`、原封不动回填进 `packetQueueIn`，并在下次 `checkImmediatelyFlush()` 或下一轮 `1ms` `flushInEveryMs()` 从队头重新轮询）。

### 1.3 设计理念：1ms Netty 轮询与严格放行时序一致性

`packetQueueIn` 每 `~1ms` 在 **Netty EventLoop** 进行一次全队列顺序轮询（将 `packetQueueIn` 原子替换出 `oldQueue` 后从头到尾逐包分发 `packetQueueInEvent`）：未通过放行检查（被 `cancel()`）的包会按遍历顺序重新压入新的 `packetQueueIn`，通过检查的包则当场调用 `packet.handle()`。

这一机制决定了**所有 `getPacketQueueInEvent()` 监听者必须严谨保持「放行时序与入队（入栈）时序完全一致」**，否则极易导致 S2C 状态包、Transaction/Ping 包与实体更新包乱序：

1. **时间戳单调放行范式（`FakeLag`）**：
   - 参见 [FakeLag.onPacketInBound](../../../../src/main/java/me/matl114/hacks/modules/extra/FakeLag.java#L51-L71)：每个入队包在创建 `PacketStorageRecvImpl` 时都锁定了递增的 `timestampMS()`，轮询仅在 `System.currentTimeMillis() > timestampMS() + delayMs - 1` 时取消 `cancel()` 并放行。
   - 因为 `timestampMS` 沿队列严格非降，先入队的包必然先于后入队的包满足超时条件，从而保证**出队放行顺序与原始入站顺序 100% 一致**。
2. **状态中途变更时防止倒挂乱序（`ElytraExtra.onArmorGlideDelay` + `scheduleImmediateFlush`）**：
   - 假设队列中顺序存有 `[P1, P2, P3]`：在同一次 `flushInBoundInternal` 遍历中，`P1` 刚因 `currentDelayingArmorGlide == true` 被 `cancel()` 重新放回新 `packetQueueIn`；紧接着遍历到 `P2` 时触发退出延迟条件（如超时或图腾状态），模块将 `currentDelayingArmorGlide` 置为 `false`。
   - **若不中断当次轮询**：`for` 循环继续检查后面的 `P3` 时会看到 `currentDelayingArmorGlide == false`，导致**后入队的 `P3` 当场被 `handle()` 放行，而先入队的 `P1` 却仍滞留在新 `packetQueueIn` 中**，直接发生先入后出的乱序！
   - **正确解法**：[ElytraExtra.onArmorGlideDelay](../../../../src/main/java/me/matl114/hacks/modules/move/ElytraExtra.java#L2045-L2082) 在状态切回 `false` 的同一时刻调用 **`PacketManager.scheduleImmediateFlush()`**。在 [PacketManager.flushInBoundInternal](../../../../src/main/java/me/matl114/events/PacketManager.java#L186-L190) 中，循环遇到 `immediatelyFlush == true` 后会立刻跳过后续所有 `P3..Pn` 的重检与放行、原序放回新 `packetQueueIn`，待重新从队头轮询时按 `[P1, P2, P3...]` 原顺序统一放行，杜绝“后轮询先放行、先轮询未放行”的时序撕裂。

---

## 2. 出站队列：`packetQueueOut`、`packetQueueOutEvent` 与 `FlushAction`

### 2.1 入队拦截流程
- **注入点**：`ClientConnection.sendInternal(packet, listener, flush)`（`@WrapMethod`，此时**已处于 Netty EventLoop**）调用 `PacketManager.handleQueueOutPacket(packet, callback, conn)`。
- **注意事项**：它位于 `ClientConnection.send(...)` 之后、`sendImmediately(...)` 调度入 `channel.eventLoop()` 之后，因此：
  - `Listener.getPacketPoint()`（Send 侧）与 `sendPacketNoEvents` 的行为发生在 `sendInternal` 之前；
  - `ReadyC2SPacket`（刚进入 Play 阶段）及 `startFlushOut == true` 时不会再次入队；
  - 处于 `ClientPlayPacketListener` 时触发可取消事件 `PacketManager.getPacketQueueOutEvent()`（上下文为 `PacketStorage.Send`，额外参数 `ClientConnection`）；被 `cancel()` 后压入 `packetQueueOut` 并拦截当前网络写入。

### 2.2 冲刷 API 与 `FlushAction` 逐条控制
- **全量冲刷写出**：
  ```java
  PacketManager.flushOutBound(Runnables.doNothing());
  ```
  切换到连接所在 `channel.eventLoop()`，置 `startFlushOut = true`，对 `packetQueueOut` 中所有包依次执行 `re.send(false)` 写入通道并在末尾统一 `connection.flush()`，最后清空队列并执行 `postFlushTask`。
- **按条件过滤写出 / 丢弃 / 保留（`FlushAction`）**：
  ```java
  PacketManager.flushOutBound(storage -> {
      // 返回值：PacketManager.FlushAction.{FLUSH, DROP, QUEUE}
      return PacketManager.FlushAction.FLUSH;
  }, postFlushTask);
  ```
  - **`FLUSH`**：移除出队列并加入本批写出，最后统一 `flush()`；
  - **`DROP`**：直接从 `packetQueueOut` 移除并丢弃（不发包，典型如 `TransactionBlocker` 丢弃确认包或 `Blink` 裁剪冗余移动包）；
  - **`QUEUE`**：保留在队列中等待下次冲刷。

### 2.3 设计理念：无轮询批处理（Store + Flush）与 `PacketManager.schedule` 顺序屏障

1. **只有 Store 和 Flush，不存在周期轮询**：
   - 与 `packetQueueIn` 每 1ms 自动轮询不同，`packetQueueOut` **不存在定时轮询**——模块只在状态满足时由代码主动触发 `flushOutBound(...)`。
   - 原因是很多运动/战斗功能需要**严谨的批量发送时序**：例如 [ElytraJump](../../../../src/main/java/me/matl114/hacks/modules/move/ElytraJump.java#L104-L160) 的队列延迟模式（[#L523-L533](../../../../src/main/java/me/matl114/hacks/modules/move/ElytraJump.java#L523-L533)）：
     - 玩家起跳离地后开启截留（Store），将离地滑翔期间的移动发包统一扣留在 `packetQueueOut` 中。在此期间**服务端视角里玩家仍留在地上**，因此服务端不会像正常离散 Tick 那样持续扣除玩家起飞鞘翅耐久；
     - 直到落地后统一 `flushOutBound(...)` 将整段包一次性脉冲写出给服务端。若无法在关键节点立刻 flush（或提前泄露移动包），服务端看到的离地状态与耐久消耗结果就会完全不同。
2. **用 `PacketManager.schedule(...)` 在 Netty 线程上建立顺序屏障（Barrier）**：
   - `sendImmediately(...)` 会把发包动作 `sendInternal` 异步投递进 `channel.eventLoop()`，因此 `packetQueueOut` 的写入与冲刷都在 **Netty EventLoop** 上发生。
   - 若主线程直接修改 `queueing` 开关，会与此前尚未在 EventLoop 执行完的 `sendInternal` 产生竞态（导致上一 Tick 刚发的包错被当成新状态截留或漏截）。
   - 标准范式是将开启队列、关闭队列与冲刷全部通过 **`PacketManager.schedule(() -> ...)`** 投递到同一个单线程 FIFO 的 EventLoop 队列中充当屏障（参见 [ElytraJump](../../../../src/main/java/me/matl114/hacks/modules/move/ElytraJump.java#L104-L121) 与 [ElytraExtra](../../../../src/main/java/me/matl114/hacks/modules/move/ElytraExtra.java#L2286-L2316)）：
     ```java
     // 落地先排入冲刷屏障 -> 冲刷完才置 queueing = false
     PacketManager.schedule(() -> {
         if (queueing) {
             PacketManager.flushOutBound(() -> queueing = false);
         }
     });
     // 起跳再排入开启屏障 -> 保证在冲刷与前置发包之后才开启新一轮截留
     PacketManager.schedule(() -> queueing = true);
     ```
     借助 EventLoop 严格的 FIFO 执行顺序，确保在屏障**之前**调用 `send()` 的包一定先完成入队/冲刷，在屏障**之后**发出的包才按新状态入队。
3. **优化发送行为：多包写入缓冲区并一次性 Flush（`RotationManager`）**：
   - 除了跨 Tick 截留，`packetQueueOut` 的 Store 机制还可用于**优化单 Tick 内的发包发送行为**：把原本分散在不同阶段、多次独立 `writeAndFlush` 的多个数据包先写入缓冲区，最后统一调用 `re.send(false)` + 单次 `connection.flush()` **一次性发出**（保持原顺序不变，合并网络刷写时机）。
   - **典型案例（`RotationManager` 规避 `INTERACT - POST_MOVEMENT` 离散发包超时）**：参见 [RotationManager](../../../../src/main/java/me/matl114/hacks/modules/move/RotationManager.java#L136-L206) 与 [InteractionTasks](../../../../src/main/java/me/matl114/hacks/InteractionTasks.java#L173-L183) / [BlockRotate](../../../../src/main/java/me/matl114/hacks/modules/interact/BlockRotate.java#L147-L165)：
     - 在需要同时转向并刷新准星/交互的场景中，客户端若先发交互包（`INTERACT`）、后在移动/Snap 阶段发旋转角度包（`POST_MOVEMENT`），新角度包会晚于交互包抵达服务端；一些服务端会使用**真实时间戳**检测两包抵达的时间间隔，网络较差或抖动时离散发送极易因跨包超时而被反作弊误判。
     - 通过 `RotationManager` 的缓冲流程：**开始缓冲（`startQueuePacket()`） $\rightarrow$ `INTERACT` $\rightarrow$ `POST_MOVEMENT`（`postModify` / `snapAt`） $\rightarrow$ 停止缓冲（`flushQueuePackets()`）**（并带 `queueTick < Tasks.getTick() - 5` 防卡死保护），可将这一组包合并到同一批次统一发出，显著降低网络波动造成的超时误判概率。

---

## 3. EventLoop 调度、生命周期与常用辅助

- **线程调度**：
  - `PacketManager.schedule(Runnable)` / `PacketManager.scheduleInEventLoop(conn, Runnable)`：若当前已在 `channel.eventLoop()` 则同步执行，否则 `eventLoop().execute(...)` 投递；若连接已关闭或无 `networkHandler` 则直接运行。
- **断线与切世界自动关闭**：
  - `PacketManager` 静态块监听 `Listener.getServerLeavePoint()` 与 `Listener.getWorldSwitchPoint()` $\rightarrow$ `clearAndShutdown()`：在 EventLoop 中先广播 `PacketManager.getQueueShutdownEvent()` 通知各模块复位状态，再调用 `flushOutBound(Runnables.doNothing())` 清空残留出站包。
- **发包调度后回调（`postScheduleSendQueue`）**：
  - `PacketManager.schedulePostScheduleCallback(packet, runnable / consumer)` 基于 `WeakHashMap` 绑定具体包实例；
  - 当 `ClientConnection.sendImmediately(...)` 执行完成并于 `RETURN` 广播 `Listener.getPacketPostScheduleSendPoint()` 时，自动触发 `PacketManager.onPostPacketScheduleSend(...)` 取出并执行对应回调（如 `Attack`、`Criticals` 用于在特定 C2S 包入队/调度完毕后接续本地或后续动作）。
- **包分类判定工具**：
  - `isDisconnectOrRespawn(PacketType<?>)`（`DISCONNECT` / `START_CONFIGURATION` / `RESPAWN`）
  - `isAsyncOrNotTransactionC2SPacket(...)`（`KeepAliveC2S` / 聊天命令与补全包）
  - `isAsyncOrNotTransactionS2CPacket(...)`（`KeepAliveS2C` / 聊天 / `CloseScreenS2C` / `ChunkDataS2C`）
  - `isInventoryPacket(...)`（`ClickSlotC2SPacket` / `CloseHandledScreenC2SPacket`）
- **异步警告**：`packetQueueInEvent`、`packetQueueOutEvent` 与 `queueShutdownEvent` 均运行在 **Netty EventLoop**；在这些回调中读取或修改渲染状态、GUI 或主线程游戏状态时需注意异步并发与线程安全问题。
