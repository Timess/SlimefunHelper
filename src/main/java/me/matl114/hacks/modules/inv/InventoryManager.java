package me.matl114.hacks.modules.inv;

import java.util.ArrayDeque;
import java.util.Deque;
import java.util.function.Consumer;
import me.matl114.events.Event;
import me.matl114.events.Listener;
import me.matl114.hacks.api.BaseModule;
import me.matl114.utils.ScreenUtils;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.Screen;
import net.minecraft.client.gui.screen.ingame.CreativeInventoryScreen;
import net.minecraft.client.gui.screen.ingame.HandledScreen;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.inventory.Inventory;
import net.minecraft.network.packet.c2s.play.CloseHandledScreenC2SPacket;
import net.minecraft.network.packet.s2c.play.*;
import net.minecraft.screen.GenericContainerScreenHandler;
import net.minecraft.screen.ScreenHandler;

public class InventoryManager extends BaseModule {
    public int lastSyncId = 0;

    public HandledScreen<?> currentOpenScreen;
    public ScreenHandler currentOpenScreenHandler;

    private static final int MAX_DEQUE_SIZE = 8;
    private final Deque<ScreenHandler> historyScreens = new ArrayDeque<>();

    public static InventoryManager INSTANCE;

    public InventoryManager() {
        super("InventoryManager");
        INSTANCE = this;
    }

    @Override
    public void registerAll() {
        super.registerAll();
        registerListener(Listener.getPacketPoint().getChannel(OpenScreenS2CPacket.class), this::onOpenScreen);
        registerListener(Listener.getPacketPoint().getChannel(OpenMountScreenS2CPacket.class), this::onOpenMountScreen);
        registerListener(Listener.getPostOpenHandledScreen(), this::onOpenScreenCreate, Integer.MIN_VALUE);
        registerListener(Listener.getPostOpenHandledScreen(), this::onOpenHandledScreen, Integer.MIN_VALUE);
        registerListener(
                Listener.getPacketPoint().getChannel(CloseScreenS2CPacket.class),
                this::onCloseScreen,
                Integer.MAX_VALUE);
        registerListener(
                Listener.getPacketPoint().getChannel(CloseHandledScreenC2SPacket.class),
                this::onCloseHandledScreen,
                Integer.MAX_VALUE);

        registerListener(
                Listener.getPacketPostHandlePoint().getChannel(ScreenHandlerSlotUpdateS2CPacket.class),
                this::onScreenHandlerSlotUpdate,
                Integer.MIN_VALUE);
        registerListener(
                Listener.getPacketPostHandlePoint().getChannel(InventoryS2CPacket.class),
                this::onInventoryUpdate,
                Integer.MIN_VALUE);

        registerListener(Listener.getGameJoinPoint(), this::onGameJoin);
        registerListener(Listener.getServerLeavePoint(), this::resetTrackedScreen);
        registerListener(Listener.getWorldSwitchPoint(), this::resetTrackedScreen);
    }

    public ScreenHandler getCurrentServerScreenHandler(ClientPlayerEntity player) {
        if (player == null) {
            return null;
        }
        return currentOpenScreenHandler != null ? currentOpenScreenHandler : player.currentScreenHandler;
    }

    public Screen getCurrentServerScreen(ClientPlayerEntity player) {
        return getCurrentServerOpeningScreen(player);
    }

    public HandledScreen<?> getCurrentServerOpeningScreen(ClientPlayerEntity player) {
        if (player == null) {
            return null;
        }
        HandledScreen<?> nowScreen = currentOpenScreen;
        if (nowScreen == null && MinecraftClient.getInstance().currentScreen instanceof HandledScreen<?> handled) {
            nowScreen = handled;
        }
        return nowScreen instanceof CreativeInventoryScreen ? null : nowScreen;
    }

    private void resetTrackedScreen() {
        currentOpenScreen = null;
        currentOpenScreenHandler = null;
    }

    private void onOpenScreen(Event<OpenScreenS2CPacket> packet) {
        lastSyncId = packet.context.getSyncId();
    }

    private void onOpenMountScreen(Event<OpenMountScreenS2CPacket> packet) {
        lastSyncId = packet.context.getSyncId();
    }

    private void onOpenHandledScreen(Event<HandledScreen<?>> event) {
        resetTrackedScreen();
        HandledScreen<?> screen = event.context;
        if (screen instanceof CreativeInventoryScreen) {
            return;
        }
        currentOpenScreenHandler = screen.getScreenHandler();
        if (screen.getScreenHandler() == mc.player.currentScreenHandler) {
            currentOpenScreen = screen;
        } else {
            currentOpenScreen = null;
        }
    }

    private void onOpenScreenCreate(Event<HandledScreen<?>> eventScreen) {
        if (eventScreen.context != null && eventScreen.context.getScreenHandler() != null) {
            historyScreens.addLast(eventScreen.context.getScreenHandler());
        }
        while (historyScreens.size() > MAX_DEQUE_SIZE) {
            historyScreens.removeFirst();
        }
    }

    private void onCloseScreen(Event<CloseScreenS2CPacket> event) {
        if (event.isCancelled()) return;
        int syncId = event.context.getSyncId();
        if (currentOpenScreenHandler != null && currentOpenScreenHandler.syncId == syncId) {
            resetTrackedScreen();
        }
    }

    private void onCloseHandledScreen(Event<CloseHandledScreenC2SPacket> event) {
        if (event.isCancelled()) return;
        if (currentOpenScreenHandler != null && currentOpenScreenHandler.syncId == event.context.getSyncId()) {
            resetTrackedScreen();
        }
    }

    private void onScreenHandlerSlotUpdate(Event<ScreenHandlerSlotUpdateS2CPacket> event) {
        ClientPlayerEntity player = mc.player;
        ScreenHandler handler = currentOpenScreenHandler;
        if (player != null
                && handler != null
                && handler != player.currentScreenHandler
                && event.context.getSyncId() == handler.syncId) {
            handler.setStackInSlot(event.context.getSlot(), event.context.getRevision(), event.context.getStack());
        }
        if (player == null || mc.world == null) return;
        ScreenHandler clientHandler = player.currentScreenHandler;
        int syncId = event.context.getSyncId();
        if (mc.interactionManager.getCurrentGameMode().isSurvivalLike()
                && getCurrentServerScreenHandler(player).syncId != syncId
                && clientHandler.syncId != syncId
                && syncId != 0) {
            // maybe we click too fast that we miss something
            var pkt = event.context;
            for (var oldHandler : historyScreens) {
                if (oldHandler.syncId == syncId) {
                    oldHandler.setStackInSlot(pkt.getSlot(), pkt.getRevision(), pkt.getStack());
                    return;
                }
            }
        }
    }

    private void onInventoryUpdate(Event<InventoryS2CPacket> event) {
        ClientPlayerEntity player = mc.player;
        ScreenHandler handler = currentOpenScreenHandler;
        if (player != null
                && handler != null
                && handler != player.currentScreenHandler
                && event.context.syncId() == handler.syncId) {
            handler.updateSlotStacks(event.context.revision(), event.context.contents(), event.context.cursorStack());
        }
        if (player == null || mc.world == null) return;
        ScreenHandler clientHandler = player.currentScreenHandler;
        int syncId = event.context.syncId();
        if (mc.interactionManager.getCurrentGameMode().isSurvivalLike()
                && getCurrentServerScreenHandler(player).syncId != syncId
                && clientHandler.syncId != syncId
                && syncId != 0) {
            // maybe we click too fast that we miss something
            var pkt = event.context;
            for (var oldHandler : historyScreens) {
                if (oldHandler.syncId == syncId) {
                    oldHandler.updateSlotStacks(pkt.revision(), pkt.contents(), pkt.cursorStack());
                    return;
                }
            }
        }
    }

    private void onGameJoin() {
        lastSyncId = 0;
        historyScreens.clear();
        resetTrackedScreen();
    }

    public void executePredictInventoryAction(Inventory topInventory, Consumer<ScreenHandler> callback) {
        int nextPredictedIndex = (lastSyncId % 100) + 1;
        ClientPlayerEntity player = MinecraftClient.getInstance().player;
        ScreenHandler fakeScreenHandler = new GenericContainerScreenHandler(
                ScreenUtils.getGenericScreenType(topInventory.size()),
                nextPredictedIndex,
                player.getInventory(),
                topInventory,
                ((topInventory.size() - 1) / 9) + 1);
        ScreenHandler handler = player.currentScreenHandler;
        try {
            player.currentScreenHandler = fakeScreenHandler;
            callback.accept(fakeScreenHandler);
        } finally {
            player.currentScreenHandler = handler;
        }
    }

    public void closeServerScreen() {
        if (mc.player == null) {
            return;
        }
        var handler = getCurrentServerScreenHandler(mc.player);
        closeServerScreen(handler.syncId);
    }

    public void closeServerScreen(int syncId) {
        if (syncId != mc.player.playerScreenHandler.syncId) {
            mc.getNetworkHandler().sendPacket(new CloseHandledScreenC2SPacket(syncId));
            mc.player.currentScreenHandler = mc.player.playerScreenHandler;
        }
        // do not close other screen
        // close screen even if syncId mismatch.
        if (mc.currentScreen instanceof HandledScreen<?> handledScreen
                && handledScreen.getScreenHandler().syncId == syncId) {
            mc.setScreen(null);
        }
    }

    public void closeLocalScreen() {
        var handler = mc.player.currentScreenHandler;
        mc.getNetworkHandler().sendPacket(new CloseHandledScreenC2SPacket(handler.syncId));
        mc.player.currentScreenHandler = mc.player.playerScreenHandler;
        // do not match the handledScreen
        if (mc.currentScreen instanceof HandledScreen<?> handled
                && handler.syncId == handled.getScreenHandler().syncId) {
            mc.setScreen(null);
        }
    }
}
