// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick, ref } from "vue";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppChatComposer from "@/components/AppChatComposer.vue";
import AppWorkspaceSlot from "@/components/AppWorkspaceSlot.vue";
import { getPreviewUiState } from "@/components/preview/preview-cache";
import {
  getActiveModalStackDepth,
  getOverlayStackDepth,
  handleWorkspaceKeydown,
  pushOverlayLayer,
  removeOverlayLayer,
} from "@/composables";
import { useFileStore, useWorkspaceSlotStore } from "@/stores";
import type { FileSummary } from "@/types";

function makeFile(overrides: Partial<FileSummary> = {}): FileSummary {
  return {
    id: "502",
    conversation_id: "123",
    message_id: "458",
    turn_id: "789",
    tool_call_id: "call_1",
    kind: "artifact",
    filename: "demo.mp4",
    source_path: "outputs/demo.mp4",
    mime_type: "video/mp4",
    size_bytes: 1024,
    etag: '"etag-1"',
    sha256: null,
    url: "https://cdn.example/demo.mp4",
    content_url: "/api/v1/files/502/content",
    created_at: "2026-12-10T01:05:00Z",
    ...overrides,
  };
}

describe("P06 native textarea composer, LIFO overlay stack, and single-instance fullscreen preview", () => {
  let container: HTMLDivElement;

  beforeEach(() => {
    setActivePinia(createPinia());
    container = document.createElement("div");
    document.body.appendChild(container);
    document.body.style.overflow = "";
  });

  afterEach(() => {
    container.remove();
    document.body.style.overflow = "";
  });

  it("enforces LIFO Escape dispatch across nested overlays, ref-counted scroll lock, and blocks background shortcuts while modal is open", () => {
    const events: string[] = [];
    const modalId = Symbol("fullscreen-modal");
    const menuId = Symbol("more-menu");

    pushOverlayLayer({
      id: modalId,
      modal: true,
      lockScroll: true,
      onEscape: () => {
        events.push("modal");
        removeOverlayLayer(modalId);
      },
    });
    expect(document.body.style.overflow).toBe("hidden");
    expect(getActiveModalStackDepth()).toBe(1);

    // Background workspace shortcuts must be blocked while a modal is active
    const onNew = vi.fn();
    const blocked = handleWorkspaceKeydown(
      new KeyboardEvent("keydown", { key: "k", metaKey: true, cancelable: true }),
      {
        onNewConversation: onNew,
        onToggleSidebar: vi.fn(),
        onFocusComposer: vi.fn(),
      },
    );
    expect(blocked).toBe(false);
    expect(onNew).not.toHaveBeenCalled();

    // Push non-modal MoreMenu on top of the fullscreen modal
    pushOverlayLayer({
      id: menuId,
      modal: false,
      lockScroll: false,
      onEscape: () => {
        events.push("menu");
        removeOverlayLayer(menuId);
      },
    });
    expect(getOverlayStackDepth()).toBe(2);

    // First Escape closes ONLY the top menu, NOT the modal underneath
    document.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Escape", cancelable: true }),
    );
    expect(events).toEqual(["menu"]);
    expect(getActiveModalStackDepth()).toBe(1);
    expect(document.body.style.overflow).toBe("hidden");

    // Second Escape closes the modal and restores body overflow
    document.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Escape", cancelable: true }),
    );
    expect(events).toEqual(["menu", "modal"]);
    expect(getOverlayStackDepth()).toBe(0);
    expect(document.body.style.overflow).toBe("");
  });

  it("renders native textarea without Tab focus trap, supports IME guard, draft isolation per conversation, and setDraft backfill", async () => {
    type ComposerExposed = {
      setDraft: (text: string, options?: Readonly<{ focus?: boolean }>) => void;
    };
    const onSend = vi.fn<(content: string) => Promise<void>>().mockResolvedValue();
    const conversationKey = ref("conv-a");
    const exposed = ref<ComposerExposed | null>(null);

    const Host = defineComponent({
      setup() {
        return () =>
          h(AppChatComposer, {
            ref: (instance: unknown) => {
              exposed.value = instance as ComposerExposed | null;
            },
            disabled: false,
            loading: false,
            maxLength: 500,
            storageEnabled: true,
            conversationKey: conversationKey.value,
            handleLocalDrop: false,
            onSend,
          });
      },
    });

    const app = createApp(Host);
    app.mount(container);
    await nextTick();

    const textarea = container.querySelector<HTMLTextAreaElement>(
      '[data-testid="composer-input"]',
    );
    expect(textarea).not.toBeNull();

    // Tab must NOT be prevented (no keyboard focus trap)
    const tabEvent = new KeyboardEvent("keydown", {
      key: "Tab",
      cancelable: true,
    });
    textarea?.dispatchEvent(tabEvent);
    expect(tabEvent.defaultPrevented).toBe(false);

    // Backfill draft via setDraft (used by empty-stage starter chips)
    exposed.value?.setDraft("帮我拆解防晒霜转化率下滑", { focus: true });
    await nextTick();
    expect(textarea?.value).toBe("帮我拆解防晒霜转化率下滑");

    // IME composing Enter must NOT submit
    textarea?.dispatchEvent(new Event("compositionstart"));
    const imeEnter = new KeyboardEvent("keydown", {
      key: "Enter",
      cancelable: true,
    });
    textarea?.dispatchEvent(imeEnter);
    expect(onSend).not.toHaveBeenCalled();
    textarea?.dispatchEvent(new Event("compositionend"));

    // Switching conversationKey isolates draft A and starts draft B empty
    conversationKey.value = "conv-b";
    await nextTick();
    expect(textarea?.value).toBe("");

    // Switching back to conv-a restores its draft
    conversationKey.value = "conv-a";
    await nextTick();
    expect(textarea?.value).toBe("帮我拆解防晒霜转化率下滑");

    // Normal Enter submits draft
    const enterEvent = new KeyboardEvent("keydown", {
      key: "Enter",
      cancelable: true,
    });
    textarea?.dispatchEvent(enterEvent);
    await nextTick();
    await Promise.resolve();
    expect(onSend).toHaveBeenCalledWith("帮我拆解防晒霜转化率下滑");

    app.unmount();
  });

  it("preserves single AppFilePreview & video DOM instance across sidebar <-> fullscreen modal toggle", async () => {
    const file = makeFile();
    const fileStore = useFileStore();
    const slotStore = useWorkspaceSlotStore();
    fileStore.upsertFile("123", file);
    slotStore.openFile(file.id);

    const Host = defineComponent({
      setup() {
        return () =>
          h(AppWorkspaceSlot, {
            conversationId: "123",
            storageEnabled: true,
          });
      },
    });

    const app = createApp(Host);
    app.mount(container);
    await nextTick();

    const sidebarVideo = document.querySelector<HTMLVideoElement>(
      '[data-testid="preview-media"] video',
    );
    expect(sidebarVideo).not.toBeNull();

    // Open fullscreen modal: same video DOM element should be teleported, NOT recreated
    slotStore.openFullscreenFile(file.id);
    await nextTick();
    await nextTick();

    const modalVideos = document.querySelectorAll<HTMLVideoElement>(
      '[data-testid="preview-media"] video',
    );
    expect(modalVideos).toHaveLength(1);
    expect(modalVideos[0]).toBe(sidebarVideo);

    // Close fullscreen modal: same video DOM element teleports back to sidebar
    slotStore.closeFullscreenFile();
    await nextTick();
    await nextTick();

    const returnedVideo = document.querySelector<HTMLVideoElement>(
      '[data-testid="preview-media"] video',
    );
    expect(returnedVideo).toBe(sidebarVideo);

    app.unmount();
  });

  it("does not pollute the next media file's cached playback time when switching files", async () => {
    const fileStore = useFileStore();
    const slotStore = useWorkspaceSlotStore();
    const fileA = makeFile({ id: "601", filename: "a.mp4", content_url: "/api/v1/files/601/content" });
    const fileB = makeFile({ id: "602", filename: "b.mp4", content_url: "/api/v1/files/602/content" });
    fileStore.upsertFile("123", fileA);
    fileStore.upsertFile("123", fileB);
    slotStore.openFile(fileA.id);

    const Host = defineComponent({
      setup() {
        return () =>
          h(AppWorkspaceSlot, {
            conversationId: "123",
            storageEnabled: true,
          });
      },
    });
    const app = createApp(Host);
    app.mount(container);
    await nextTick();

    const video = document.querySelector<HTMLVideoElement>('[data-testid="preview-media"] video');
    expect(video).not.toBeNull();
    Object.defineProperty(video!, "currentTime", { value: 42, writable: true, configurable: true });
    vi.spyOn(video!, "pause").mockImplementation(() => undefined);

    slotStore.openFile(fileB.id);
    await nextTick();
    await nextTick();

    expect(getPreviewUiState(fileA.id).mediaCurrentTime).toBe(42);
    expect(getPreviewUiState(fileB.id).mediaCurrentTime).toBeUndefined();

    app.unmount();
  });

  it("moves focus into teleported fullscreen preview on open and restores focus back to preview controls on close", async () => {
    const fileStore = useFileStore();
    const slotStore = useWorkspaceSlotStore();
    const file = makeFile({ id: "603", filename: "focus.mp4" });
    fileStore.upsertFile("123", file);
    slotStore.openFile(file.id);

    const Host = defineComponent({
      setup() {
        return () =>
          h(AppWorkspaceSlot, {
            conversationId: "123",
            storageEnabled: true,
          });
      },
    });
    const app = createApp(Host);
    app.mount(container);
    await nextTick();

    const expandBtn = container.querySelector<HTMLButtonElement>(
      '[data-testid="file-preview-expand"]',
    );
    expect(expandBtn).not.toBeNull();
    expandBtn!.focus();
    expandBtn!.click();
    await nextTick();
    await nextTick();
    await nextTick();

    const modal = document.querySelector<HTMLElement>('[data-testid="file-preview-modal"]');
    expect(modal).not.toBeNull();
    expect(modal!.contains(document.activeElement)).toBe(true);
    expect(document.activeElement).not.toBe(modal);

    slotStore.closeFullscreenFile();
    await nextTick();
    await nextTick();

    // No empty leaving modal shell remains after close
    expect(document.querySelector('[data-testid="file-preview-modal"]')).toBeNull();
    const returnedExpandBtn = container.querySelector<HTMLButtonElement>(
      '[data-testid="file-preview-expand"]',
    );
    expect(returnedExpandBtn).not.toBeNull();
    expect(document.activeElement).toBe(returnedExpandBtn);

    app.unmount();
  });

  it("preserves another conversation's draft when switching conversations while onSend is in-flight", async () => {
    const conversationKey = ref("conv-A");
    let resolveSend: (() => void) | null = null;
    const onSend = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveSend = resolve;
        }),
    );

    const Host = defineComponent({
      setup() {
        return () =>
          h(AppChatComposer, {
            conversationKey: conversationKey.value,
            disabled: false,
            loading: false,
            maxLength: 500,
            storageEnabled: false,
            onSend,
          });
      },
    });

    const app = createApp(Host);
    app.mount(container);
    await nextTick();

    const textarea = container.querySelector<HTMLTextAreaElement>("textarea");
    expect(textarea).not.toBeNull();

    // Seed draft in conv-B first
    conversationKey.value = "conv-B";
    await nextTick();
    textarea!.value = "conv-B unsent draft";
    textarea!.dispatchEvent(new Event("input"));
    await nextTick();

    // Switch back to conv-A, type draft, and start in-flight send
    conversationKey.value = "conv-A";
    await nextTick();
    textarea!.value = "conv-A outgoing message";
    textarea!.dispatchEvent(new Event("input"));
    await nextTick();

    const sendButton = container.querySelector<HTMLButtonElement>(
      '[data-testid="composer-send"]',
    );
    expect(sendButton).not.toBeNull();
    sendButton!.click();
    await nextTick();
    expect(onSend).toHaveBeenCalledWith("conv-A outgoing message");

    // User switches to conv-B before conv-A's onSend resolves
    conversationKey.value = "conv-B";
    await nextTick();
    expect(textarea!.value).toBe("conv-B unsent draft");

    // Now conv-A's onSend resolves
    resolveSend!();
    await new Promise<void>((resolve) => {
      setTimeout(resolve, 0);
    });
    await nextTick();

    // conv-B's draft MUST remain intact, while conv-A's draft was cleared
    expect(textarea!.value).toBe("conv-B unsent draft");
    conversationKey.value = "conv-A";
    await nextTick();
    expect(textarea!.value).toBe("");

    app.unmount();
  });
});
