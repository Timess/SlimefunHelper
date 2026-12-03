# Listener 完整生命周期、线程模型与 Null Check

本章基于 `MinecraftClient.render()` / `tick()`、`ClientWorld.tickEntities()`、`ClientConnection` 源码与项目 `mixins/events/*`、`Listener`、`PacketManager` 注入点梳理完整执行时序。

---

## 1. 以 `newTick` 对齐的客户端整帧与 Tick 执行流

原版主循环在 `MinecraftClient.render(true)` 中实际按「`packetApplyBatcher.apply()` + `runTasks()` $\rightarrow$ `0..min(10, i)` 次 `tick()` $\rightarrow$ `gameRenderer.render()`」顺序执行；**若以一次 Game Tick（`newTick`）作为逻辑周期起点对齐**，从当前 `newTick` 到下一个 `newTick` 之间的完整时序如下：

```text
[Loop 起点: newTick — MinecraftClient.tick()]
 ├── gameRenderer.updateCrosshairTarget(1.0F) + tutorialManager.tick()
 │      ▲ [crosshairTarget 更新位置 #1] Tick 内准星更新 (tickProgress=1.0F), 早于 PreTick 与 handleInputEvents()
 ├── 1. PreTick          ──► Tasks.updateTickCounter() ─► Listener.getPreTick() (Tasks.doPreTick)
 ├── 2. PreGameTick      ──► [player != null] Listener.getPreGameTick()
 ├── interactionManager.tick() + currentScreen.tick() + overlay.tick()
 ├── 3. PreInputEvent    ──► Listener.getPreHandleInputEvents()
 │      ├── 无界面: Cancelable，决定是否执行原版 handleInputEvents()
 │      └── 有界面: [player != null] 默认 isCancelled()==true，需显式 cancel(false) 才放行
 ├──    (handleInputEvents() 内读取 options.attackKey/useKey 等，触发 KeyboardInput / attackAction / mineBlockAction / itemUseAction / playerScrollHotBar)
 ├── 4. PostInputEvent   ──► Listener.getPostHandleInputEvents()
 ├── [world != null && !paused] world.tickEntities()
 │    ├── 5. Movement (ClientPlayerEntity)
 │    │    ├── ClientWorldEvents: EntityPreTickListener
 │    │    ├── ClientPlayerEntity.tick() 头部:
 │    │    │     Listener.getClientPlayerPreTickPoint()
 │    │    │     ──► LegalMovementManager.preProgress() [MovementModifier.shouldApply -> preTick -> applyPreTickModify]
 │    │    ├── tickMovement() input.tick() 后:   (KeyboardInput.tick() 在此读取 options.forwardKey..sneakKey)
 │    │    │     Listener.getPlayerKeyboardInputTick()
 │    │    │     ──► LegalMovementManager.postInputTick() [MovementModifier.applyAfterInputTick + moveFix]
 │    │    ├── PlayerEntity.travel():
 │    │    │     Listener.getPlayerTravelingTick()
 │    │    │     ──► preTravelTick [applyBeforeTravelTick] -> 原版 travel -> postTravelTick [applyAfterTravelTick]
 │    │    ├── 发移动包前:
 │    │    │     Listener.getClientPlayerSendMovementPoint()
 │    │    │     ──► preInputProgress / preMovementProgress [applyBeforeInputPacketModify / applyBeforeMovementPacketModify]
 │    │    ├── 发移动包后:
 │    │    │     Listener.getClientPlayerPostSendMovementPoint()
 │    │    │     ──► LegalMovementManager.postProgress() [MovementModifier.postModify]
 │    │    └── ClientWorldEvents finally: EntityPostTickListener
 │    └── 6. OtherEntities (其余实体 & 乘客)
 │         └── ClientWorldEvents: EntityPreTickListener -> entity.tick() -> EntityPostTickListener
 ├── 7. PostEntities     ──► [player != null, world.tickBlockEntities() 前]
 │    └── Listener.getClientPlayerPostUpdatePoint()
 │    └── LegalMovementManager.postTickEntities() [MovementModifier.postTick + resetRot 恢复视角]
 ├── world.tickBlockEntities() (blockEntityTickListener) + world.tick() + particleManager.tick()
 ├── 8. PostGameTick     ──► [world != null && player != null, send(TICK_END) 前] Listener.getPostGameTick()
 ├── 9. TICK_END         ──► 原版发送 ClientTickEndC2SPacket.INSTANCE
 └── 10. PostTick        ──► Listener.getPostTick() ([player != null] Tasks.doGameTick -> Tasks.doPostTick; clickExecutor.reset())

[Tick 间期: Render & Handle Network Packet（直至下一个 newTick 开始）]
 ├── 11. Render（本帧渲染：mouse.tick() -> gameRenderer.render()）
 │    ├── this.mouse.tick()                            (在 gameRenderer.render 前每渲染帧执行)
 │    │    ├── 触发 Screen.mouseMoved/mouseDragged 或无界面 MouseEvents.onScreenNull -> Listener.getMouseMove() / getMouseDrag()
 │    │    ├── ▲ [鼠标滑动转视角位置] [isCursorLocked() && player != null] Mouse.updateMouse(timeDelta)
 │    │    │      ─► player.changeLookDirection(...) [MouseEvents: Listener.getPlayerChangeLook()] 立即更新 yaw/pitch
 │    │    └── 清空 cursorDeltaX / cursorDeltaY
 │    ├── gameRenderer.renderWorld() 头部: updateCrosshairTarget(tickProgress)
 │    │      ▲ [crosshairTarget 更新位置 #2] Render 插值准星更新 (使用刚刚转好的视角刷新方块轮廓与实体准星)
 │    ├── 3D 世界渲染: WorldRenderer.render 末尾 ─► RenderListener.renderWorldTasks() ─► RenderListener.getRender3DEvent()
 │    ├── 2D HUD 渲染: InGameHud.render 末尾     ─► RenderListener.getRender2DEvent()
 │    ├── Screen / Slot / Tooltip 渲染          ─► renderScreen / renderSlot / renderTooltipEvent
 │    └── window.swapBuffers() -> RenderSystem.flipFrame() -> GLFW.glfwPollEvents()
 │           └── 收集鼠标位移/按键/滚轮与键盘事件，调用 mc.execute(...) 投递到主线程队列（尚未写入 options.keys 与视角）
 └── 12. Handle Network Packet & runTasks（进入下一轮 MinecraftClient.render(true) 头部）
      ├── packetApplyBatcher.apply() ──► NetworkThreadUtilsEvents ─► Listener.callPacketHandleEvent()
      │    ├── Listener.getPacketPreHandlePoint()   (主线程, Cancelable)
      │    ├── packet.apply(packetListener)          (原版修改世界/实体/容器; Bundle 包内子包同流程)
      │    └── Listener.getPacketPostHandlePoint()  (主线程, Broadcast)
      ├── this.runTasks()                            (执行 mc.execute(...) 队列)
      │    ├── Mouse.onCursorPos(...)                ──► 仅累计 cursorDeltaX / cursorDeltaY（暂不转视角，留给本帧 11. mouse.tick）
      │    ├── Mouse.onMouseScroll(...)              ──► SimpleInputManager / Listener.getPlayerScrollHotBar()
      │    ├── Mouse.onMouseButton(...) / Keyboard.onKey(...)
      │    ├── ▲ [options.keys 写入位置] 无界面时 KeyBinding.setKeyPressed / onKeyPressed（锁鼠时 KeyBinding.updatePressedStates）
      │    └── ▲ [原生 GUI clickSlot 响应位置] HandledScreen.mouseClicked/keyPressed ─► onMouseClick()
      │           ─► mc.interactionManager.clickSlot(...) [ClientPlayerInteractionManagerEvents: PreClickSlot -> Click -> PostClickSlot]
      └── [renderTickCounter 判断 i == 0] 直接再次进入 11. Render（高帧率下帧间重复 12 -> 11，直到 i >= 1 才回到 Loop 起点 newTick）
```

### 各阶段关键语义补充

1. **`PreTick` / `PreGameTick`**：
   - `PreTick` 紧接在 `Tasks.updateTickCounter()` 之后，无论是否进入世界（包括主菜单、断线重连）都会每 Tick 触发；`Tasks` 在此消费 `preTaskQueue`（`scheduleDelayedPre` 等）。
   - `PreGameTick` 仅在 `mc.player != null` 时触发。
2. **`PreInputEvent` / `PostInputEvent`**：
   - 无 `currentScreen` 且无 `overlay` 时直接包裹 `MinecraftClient.handleInputEvents()`；`PreHandleInputEvents` 可取消原版按键与攻击/交互逻辑。
   - **重要差异**：有 `currentScreen` 或 `overlay` 时（且 `mc.player != null`），Mixin 构造的是**默认已 cancelled（`re.cancel()`）**的 `Event<Void>`；只有像 `GuiInteract` 这样的模块主动调用 `event.cancel(false)`，才会临时置空 `currentScreen` 执行 `handleInputEvents()`。
3. **`Movement` 与 `OtherEntities` 的遍历关系**：
   - 原版 `ClientWorld.tickEntities()` 遍历 `this.entityList`（同时包含 `ClientPlayerEntity` 与其他实体）。所有实体均受 `ClientWorldEvents` 的 `EntityPreTickListener` / `EntityPostTickListener` 包裹；当遍历到 `ClientPlayerEntity` 时额外触发 `ClientPlayerPreTickPoint` 与 `LegalMovementManager.MovementModifier` 全套回调。
   - `MovementModifier` 优先级常量按升序执行：`PRIORITY_LOW` (`-100000`)、`PRIORITY_COMMON` (`0`)、`PRIORITY_HIGH` (`100000`)、`PRIORITY_HIGHEST` (`10000000`)、`PRIORITY_MONITOR` (`Integer.MAX_VALUE - 1`)。
4. **`PostEntities`**：
   - 在 `world.tickEntities()` 全部实体（包括玩家与其他实体）都 Tick 完毕、`world.tickBlockEntities()` 之前触发。`LegalMovementManager.postTickEntities()` 在此调用每个 modifier 的 `postTick(event, enabledThisTick)`（返回 `false` 自动移除），并执行 `resetRot` 视角复原。
5. **`PostGameTick` $\rightarrow$ `TICK_END` $\rightarrow$ `PostTick`**：
   - `PostGameTick` 位于 `world != null` 块内部、发送 `ClientTickEndC2SPacket.INSTANCE` 之前（`player != null` 才广播）。
   - `TICK_END` 由原版在 `MinecraftClient.tick()` 发出 `ClientTickEndC2SPacket`（`1.21.2+` 反作弊会据此划分客户端 Tick 边界；在 `InvExtra` / `CombatExtra` / `PacketOrderManager` 等模块中需严格区分在 `PostGameTick` 还是 `PostTick` 发包）。
   - `PostTick` 位于 `tick()` 最末尾，主菜单也会触发；`Tasks.onPostTick` 在此先当 `mc.player != null` 时执行 `registerGameTask`（如重置 `InvTasks.clickExecutor` 配额），再执行 `doPostTick()`。
6. **Render 与 Handle Network Packet（原版 Render Tick 边界）**：
   - **主线程位置**：在 MC 1.21.11 原版 `MinecraftClient.render(boolean tick)` 中，`packetApplyBatcher.apply()` 与 `runTasks()` 位于 `if (tick)` 分支头部（**`tick()` 循环之前、`gameRenderer.render()` 之前**）；只要帧率 > 20 FPS，两次 `newTick` 之间即使 `i == 0`（本帧无 `tick()`），每次渲染帧首仍会触发 `packetApplyBatcher.apply()` 处理入站包，因此表现为与 `Render` 混频执行。
   - **多 Tick 追帧特例（`i > 1`）**：当发生卡顿需要连续补跑 `2..min(10, i)` 次 `tick()` 时，同一 `render(true)` 帧内的连续多个 `newTick` 之间**不会**穿插 `Render` 与 `packetApplyBatcher.apply()`（整批 `tick()` 跑完后才进 `Render`，下一帧首再统一 `apply()`）。
   - `Render3DEvent` 发生在 `WorldRenderer.render` 末尾（栈已含相机位置矩阵），`Render2DEvent` 发生在 `InGameHud.render` 末尾。
7. **`clickSlot` 响应位置**：
   - **原生玩家 GUI 点击**：发生在 `render(true)` 头部的 **`runTasks()`**（`newTick` 开始前，甚至 `i == 0` 的纯渲染帧也会响应）——`Mouse.onMouseButton` / `Keyboard.onKey` $\rightarrow$ `HandledScreen.mouseClicked` / `keyPressed` $\rightarrow$ `HandledScreen.onMouseClick` $\rightarrow$ `mc.interactionManager.clickSlot(...)`。
   - **模块/限速点击**：在模块对应 Tick 阶段（或 `InvTasks.getClickExecutor()` 经 `Tasks.registerGameTask` 触发、于 `10. PostTick` 重置配额）调用 `mc.interactionManager.clickSlot(...)`。
   - 所有进入 `interactionManager.clickSlot(...)` 的调用均经 `ClientPlayerInteractionManagerEvents.onClickSlotWrapper`：依次触发 `Listener.getPreClickSlot()`（可取消） $\rightarrow$ 原版 `clickSlot` 发包 $\rightarrow$ `Listener.getPostClickSlot()`。
8. **`options.keys`（`KeyBinding`）写入与消费位置**：
   - **事件采集 vs 真正写入**：帧尾 `swapBuffers()` $\rightarrow$ `RenderSystem.flipFrame()` 中的 `GLFW.glfwPollEvents()` 仅通过 `mc.execute(...)` 把 `Mouse.onMouseButton` / `Keyboard.onKey` 投入任务队列；**真正写入 `mc.options.*Key`（`KeyBinding.setKeyPressed` / `onKeyPressed`，以及 `Mouse.lockCursor()` 时的 `KeyBinding.updatePressedStates()`）发生在下一帧 `render(true)` 头部的 `this.runTasks()`**（高帧率下 `i == 0` 的帧也会即时写入 `timesPressed` 与 `pressed`）。
   - **Tick 内读取消费**：`attackKey` / `useKey` / 热键在 `PreInputEvent` $\sim$ `PostInputEvent`（`handleInputEvents()`）中消费；移动键（`forwardKey` / `backKey` / `leftKey` / `rightKey` / `jumpKey` / `sneakKey`）在 `5. Movement` 的 `KeyboardInput.tick()` 中读取。
9. **`crosshairTarget` 更新位置**：
   - **Tick 内（#1）**：`MinecraftClient.tick()` 开头、`PreTick` 之前执行 `gameRenderer.updateCrosshairTarget(1.0F)`，同时刷新 `mc.crosshairTarget` 与 `mc.targetedEntity`，供随后 `PreTick` 与 `handleInputEvents()` 使用。
   - **Render 内（#2）**：`GameRenderer.renderWorld()` 开头按渲染插值进度调用 `updateCrosshairTarget(tickProgress)`。若模块在 `PreTick` 或 `Movement` 中修改了玩家朝向（如 `RotationManager`），**切勿直接依赖 `mc.crosshairTarget` 的旧结果**，应通过 `RaycastUtils` 基于新朝向重算。
10. **鼠标行为输入与鼠标滑动转视角**：
    - **帧尾入队**：`window.swapBuffers()` $\rightarrow$ `GLFW.glfwPollEvents()` 触发 `Mouse.setup(...)` 中的 GLFW 回调，把 `onCursorPos`、`onMouseButton`、`onMouseScroll` 通过 `mc.execute(...)` 投递到主线程队列。
    - **帧首 `runTasks()` 处理按键/滚轮/累计位移**：
      - `onMouseButton`：触发 `SimpleInputManager.onMouseClick`；有界面时执行 `screen.mouseClicked/mouseReleased`（含 `HandledScreen.onMouseClick`），无界面时写入 `KeyBinding`。
      - `onMouseScroll`：触发 `SimpleInputManager.onMouseScroll` 与快捷栏切换 `Listener.getPlayerScrollHotBar()`。
      - `onCursorPos`：**只更新 `x/y` 并累加 `cursorDeltaX / cursorDeltaY`**，此时尚不转动玩家视角。
    - **Render 阶段 `mc.mouse.tick()` 执行移动事件与视角转动**：在 `MinecraftClient.render()` 内、`gameRenderer.render()` 之前调用 `this.mouse.tick()`：先触发 `Listener.getMouseMove()` / `Listener.getMouseDrag()`（分别覆盖有界面 `Screen.mouseMoved/mouseDragged` 与无界面 `MouseEvents.onScreenNull`），再在 `isCursorLocked() && player != null` 时调用 `Mouse.updateMouse(timeDelta)` $\rightarrow$ `player.changeLookDirection(...)`（经 `MouseEvents` 触发 `Listener.getPlayerChangeLook()`）直接修改玩家 `yaw/pitch`，随后清零 `cursorDeltaX/Y` 并紧接着进入 `gameRenderer.renderWorld()` 更新插值 `crosshairTarget`。

---

## 2. 网络线程（Netty EventLoop）与 `PacketManager` 队列生命周期

> `PacketManager` 双队列（`packetQueueIn` / `packetQueueOut`）、`FlushAction` 筛选冲刷与发包调度后回调的完整 API 专题见 [09-packet-manager.md](09-packet-manager.md)。

### 2.1 入站接收流程（S2C，Netty EventLoop $\rightarrow$ 主线程）

```text
[Netty EventLoop] ClientConnection.channelRead0(ctx, packet)   (order = -999)
 ├── 1. PacketManager.handleQueueInPacket(packet, conn)
 │    ├── 若 !startFlushIn: checkImmediatelyFlush()
 │    └── [Play 阶段] 触发 PacketManager.getPacketQueueInEvent() (Cancelable)
 │         └── 若被 cancel(): 入队 PacketManager.packetQueueIn 并直接拦截后续接收 (ci.cancel())
 │         └── 后续由 ScheduleService 每 1ms (或 scheduleImmediateFlush) 在 EventLoop 取出 -> packet.handle()
 │
 ├── 2. Listener.acceptS2CPacket(conn, packet)   ◄── Netty 线程上的 PacketPoint (S2C 接收侧)
 │    ├── 若为 BundleS2CPacket: unpackMultiPacket 递归拆分子包，支持单包修改/取消后重组
 │    └── 单包触发 Listener.getPacketPoint() (Cancelable + Modifiable)
 │         ├── 所有 S2C 包通用通道: Listener.getPacketPoint().getPacketReceiveChannel()
 │         ├── 指定包类通道: Listener.getPacketPoint().getChannel(SomeS2CPacket.class)
 │         └── 若被 cancel(): 直接丢弃该包；若被修改: 替换 packet 继续向下传递
 │
 └── 3. 原版 ClientConnection.handlePacket(packet, packetListener)
      ├── 多数 Play 包: NetworkThreadUtils.forceMainThread 抛 OffThreadException -> 入队 mc.packetApplyBatcher
      │    └── 等待下一帧 主线程 render() 开头 packetApplyBatcher.apply() -> callPacketHandleEvent()
      └── 异步重要包 / 已在主线程路径: 按 NetworkThreadUtilsEvents / ClientConnectionEvents 直接走 callPacketHandleEvent()
```

### 2.2 出站发送流程（C2S，主线程（常见发包） $\rightarrow$ Netty EventLoop）

```text
[调用线程（一般即客户端主线程，绝大部分常见发包默认为主线程发送）] ClientConnection.send(packet, listener, flush)
 ├── 1. Listener.sendC2SPacket(conn, packet)     ◄── PacketPoint (C2S 发送侧，一般运行在主线程)
 │    └── 触发 Listener.getPacketPoint() (Cancelable + Modifiable)
 │         ├── 所有 C2S 包通用通道: Listener.getPacketPoint().getPacketSendChannel()
 │         ├── 指定包类通道: Listener.getPacketPoint().getChannel(SomeC2SPacket.class)
 │         └── 注意: Listener.sendPacketNoEvents(...) 会直接提交到 Netty eventLoop 调用 sendInternal，跳过此步
 │
 ├── 2. ClientConnection.sendImmediately(...)
 │    └── 调度至 channel.eventLoop() 后于 RETURN 广播 Listener.getPacketPostScheduleSendPoint()
 │        (同步触发 PacketManager.onPostPacketScheduleSend 执行 schedulePostScheduleCallback 回调)
 │
 └── [Netty EventLoop] ClientConnection.sendInternal(packet, listener, flush)
      └── 3. PacketManager.handleQueueOutPacket(packet, callback, conn)
           └── 若 !startFlushOut && !ReadyC2SPacket && Play 阶段:
                触发 PacketManager.getPacketQueueOutEvent() (Cancelable)
                └── 若被 cancel(): 压入 PacketManager.packetQueueOut (PacketStorageSendImpl) 并拦截写入
                └── 直到模块调用 PacketManager.flushOutBound(...) 时在 EventLoop 按 FlushAction 写出并 flush()
```

> **PacketEventChannel 使用与跨线程约束**：
> - `Listener.getPacketPoint()`（以及 `getPacketPreHandlePoint()`、`getPacketPostHandlePoint()`、`getPacketPostScheduleSendPoint()`）均为 `PacketEventChannel`：
>   - 监听所有 **S2C** 包使用 `.getPacketReceiveChannel()`；监听所有 **C2S** 包使用 `.getPacketSendChannel()`；监听特定包类型使用 `.getChannel(XxxPacket.class)`（旧 API `getPacketAcceptPoint` / `getPacketSendPoint` 已弃用）。
> - **`PacketPoint` 线程边界**：
>   - **在 `PacketPoint` 中，入站包（S2C 接收侧）才是在 Netty 线程（EventLoop）上执行的**；而出站包（C2S 发送侧）触发在 `ClientConnection.send(...)` 切入 Netty 之前，**一般是在主线程运行的，绝大部分常见发包都可以默认为主线程发送**。
>   - **异步线程警告**：**`PacketPoint` 入站 S2C 通道** 以及 **`PacketManager.getPacketQueueInEvent` / `getPacketQueueOutEvent`**（`sendInternal` 已切入 `channel.eventLoop()`）运行在 **Netty EventLoop**；在这些回调中修改主线程游戏状态时，**需注意异步并发与线程安全问题**，或通过 `mc.execute(...)` 切回主线程 / 改用主线程的 `getPacketPreHandlePoint` 与 `getPacketPostHandlePoint`）。
> - 断线重连或切换世界时，`PacketManager` 会自动监听 `ServerLeavePoint` 与 `WorldSwitchPoint` 调用 `clearAndShutdown()` 广播 `queueShutdownEvent` 并冲刷 `packetQueueOut`。

---

## 3. Null Check 规范（何时判空 vs 生命周期保证）

`BaseModule.checkNull()` 的实现为 `mc.player == null || mc.world == null`；**当 `checkNull() == false` 时，已经蕴含了 `mc.player != null`、`mc.world != null`、`mc.interactionManager != null`、`mc.getNetworkHandler() != null` 等关键字段非 `null`**（无需重复判断这些字段）。

| 事件 / 回调 | 线程 | 是否保证非空 | 开发要求 |
| :--- | :--- | :--- | :--- |
| `PreTick` / `PostTick` | 主线程 | **不保证** | 标题画面、加载界面、断线重连期间都会触发，**必须**调用 `if (checkNull()) return;` |
| `PreHandleInputEvents` / `PostHandleInputEvents` | 主线程 | **不完全保证** | 无界面分支下未强制判空 `player`，涉及玩家/世界操作时**建议** `if (checkNull()) return;`；注意有界面分支下 `PreHandleInputEvents` 初始为 `isCancelled() == true` |
| 按键/鼠标输入、`hotKeyTriggeredListener`、`onEnableModule()` / `onDisableModule()` | 主线程 | **不保证** | 可能在主菜单或无世界时触发，涉及游戏对象时**必须** `checkNull()` |
| `Render2DEvent` / `Render3DEvent` | 渲染(主)线程 | **建议显式检查** | 涉及 `mc.player` / `mc.world` 访问时统一 `if (checkNull()) return;` |
| `PacketPoint`（C2S 出站发送侧） | **调用线程（一般为主线程）** | **不完全保证** | 绝大部分常见发包默认在主线程触发，但登录/配置阶段或极少数异步/Netty 响应包可能非主线程或无玩家，涉及游戏对象时建议 `checkNull()` |
| `PacketPoint`（S2C 接收侧）、`packetQueueInEvent`、`packetQueueOutEvent` | **Netty EventLoop** | **不保证** | 运行在 Netty 线程且登录/配置阶段也会触发，务必判空；**警告：跨线程读写渲染/游戏状态时需注意异步并发问题**（按需同步或 `mc.execute(...)`） |
| `packetPreHandlePoint` / `packetPostHandlePoint` | 主线程（多数包） | **不保证** | 配置/登录阶段或切世界包到达时 `mc.player` / `mc.world` 可能为空，仍建议 `checkNull()` |
| `PreGameTick` / `PostGameTick` | 主线程 | **已保证 `mc.player != null`** | `PostGameTick` 同时位于 `world != null` 分支内；若需访问 `mc.world` 或 `mc.interactionManager`，仍可按需防御性判空 |
| `ClientPlayerPreTickPoint`、`ClientPlayerSendMovementPoint`、`ClientPlayerPostSendMovementPoint`、`ClientPlayerPostUpdatePoint`、`PlayerKeyboardInputTick`、`PlayerTravelingTick`、`MovementModifier` 全部回调 | 主线程 | **已保证 `mc.player` 与 `mc.world` 就绪** | 由 `checkClientPlayer()`（`this == mc.player`）与 `world.tickEntities()` 保障，可直接使用 `mc.player` / `mc.world` |
| `Tasks.registerGameTask(...)` | 主线程 | **已保证 `mc.player != null`** | 由 `Tasks.onPostTick` 在 `mc.player != null` 时调度 |
