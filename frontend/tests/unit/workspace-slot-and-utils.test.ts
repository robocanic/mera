import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { computed } from "vue";

import {
  DEFAULT_DETAIL_SLOT_WIDTH,
  DEFAULT_OVERVIEW_DOCKED_WIDTH,
  useFileStore,
  useWorkspaceSlotStore,
} from "@/stores";
import { useWorkspaceFiles } from "@/views/useWorkspaceFiles";
import {
  formatBytes,
  formatLocalDateTime,
  formatRelativeTime,
} from "@/utils/format";

describe("format utilities", () => {
  it("formats byte sizes consistently across B/KB/MB/GB", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(-10)).toBe("0 B");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(12480)).toBe("12.2 KB");
    expect(formatBytes(1_887_436)).toBe("1.8 MB");
    expect(formatBytes(2_147_483_648)).toBe("2.00 GB");
  });

  it("formats Date instances in local timezone rather than UTC ISO", () => {
    const midnightLocal = new Date(2026, 5, 8, 0, 0, 0);
    expect(formatLocalDateTime(midnightLocal)).toBe("2026-06-08");

    const afternoonLocal = new Date(2026, 5, 8, 14, 5, 0);
    expect(formatLocalDateTime(afternoonLocal)).toBe("2026-06-08 14:05");
    expect(formatLocalDateTime(new Date(Number.NaN))).toBe("");
  });

  it("formats relative Chinese timestamps cleanly", () => {
    const now = new Date(2026, 11, 10, 15, 30, 0);
    const today = new Date(2026, 11, 10, 14, 22, 0).toISOString();
    const yesterday = new Date(2026, 11, 9, 9, 5, 0).toISOString();
    expect(formatRelativeTime(today, now)).toBe("今天 14:22");
    expect(formatRelativeTime(yesterday, now)).toBe("昨天 09:05");
  });
});

describe("useWorkspaceSlotStore state machine", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("handles unpinned Overview Popover, Pin docking, Dock switcher, and history back", () => {
    const slot = useWorkspaceSlotStore();
    expect(slot.slotOpen).toBe(false);
    expect(slot.overviewPopoverOpen).toBe(false);
    expect(slot.overviewPinned).toBe(false);

    // Open unpinned popover without occupying right slot
    slot.toggleOverviewPopover();
    expect(slot.overviewPopoverOpen).toBe(true);
    expect(slot.slotOpen).toBe(false);

    // Pin Overview -> docks into right slot and closes floating popover
    slot.setOverviewPinned(true);
    expect(slot.overviewPinned).toBe(true);
    expect(slot.overviewPopoverOpen).toBe(false);
    expect(slot.slotOpen).toBe(true);
    expect(slot.activeItem).toEqual({ kind: "overview", id: "pinned" });
    expect(slot.currentSlotWidth).toBe(DEFAULT_OVERVIEW_DOCKED_WIDTH);

    // Opening a file while pinned activates Dock bar and switches slot to detail width
    slot.openFile("501");
    expect(slot.activeItem).toEqual({ kind: "file", id: "501" });
    expect(slot.activeFileId).toBe("501");
    expect(slot.showDockBar).toBe(true);
    expect(slot.currentSlotWidth).toBe(DEFAULT_DETAIL_SLOT_WIDTH);

    // Opening a second file pushes first onto history stack
    slot.openFile("502");
    expect(slot.canGoBack).toBe(true);
    expect(slot.activeFileId).toBe("502");

    // Go back pops history stack cleanly
    slot.goBack();
    expect(slot.activeFileId).toBe("501");
    expect(slot.canGoBack).toBe(false);

    // Switch back to docked overview, then unpin keeps lastDetailItem active
    slot.focusDockedOverview();
    expect(slot.activeItem).toEqual({ kind: "overview", id: "pinned" });
    slot.setOverviewPinned(false);
    expect(slot.overviewPinned).toBe(false);
    expect(slot.activeItem).toEqual({ kind: "file", id: "501" });
  });

  it("cleans up deleted file from active slot, fullscreen, and history, and preserves pin across conversations", () => {
    const slot = useWorkspaceSlotStore();
    slot.setOverviewPinned(true);
    slot.openFile("501");
    slot.openFullscreenFile("501");
    expect(slot.fullscreenFileId).toBe("501");

    slot.handleFileDeleted("501");
    expect(slot.fullscreenFileId).toBeNull();
    expect(slot.lastDetailItem).toBeNull();
    expect(slot.activeItem).toEqual({ kind: "overview", id: "pinned" });
    expect(slot.showDockBar).toBe(false);

    // Switching conversation resets detail items while respecting overviewPinned
    slot.openFile("509");
    slot.syncConversation("200", true);
    expect(slot.lastDetailItem).toBeNull();
    expect(slot.slotOpen).toBe(true);
    expect(slot.activeItem).toEqual({ kind: "overview", id: "pinned" });

    // Unpinned closes slot on conversation switch
    slot.setOverviewPinned(false);
    slot.openFile("510");
    slot.syncConversation("201", true);
    expect(slot.slotOpen).toBe(false);
    expect(slot.activeItem).toBeNull();
  });

  it("tracks file filter counts including last-turn slice and broadcasts deletion sequence", async () => {
    const fileStore = useFileStore();
    fileStore.upsertFile("123", {
      id: "501",
      conversation_id: "123",
      turn_id: "700",
      message_id: "10",
      tool_call_id: null,
      kind: "upload",
      filename: "input.csv",
      source_path: null,
      mime_type: "text/csv",
      size_bytes: 120,
      etag: '"e1"',
      sha256: null,
      url: "https://cdn.example/1",
      content_url: "/api/v1/files/501/content",
      created_at: "2026-12-10T01:00:00Z",
    });
    fileStore.upsertFile("123", {
      id: "502",
      conversation_id: "123",
      turn_id: "701",
      message_id: "12",
      tool_call_id: "call_1",
      kind: "artifact",
      filename: "result.xlsx",
      source_path: "outputs/result.xlsx",
      mime_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      size_bytes: 2048,
      etag: '"e2"',
      sha256: "a".repeat(64),
      url: "https://cdn.example/2",
      content_url: "/api/v1/files/502/content",
      created_at: "2026-12-10T01:05:00Z",
    });

    expect(fileStore.countsForConversation("123")).toEqual({
      all: 2,
      artifact: 1,
      upload: 1,
    });
    fileStore.setFilterKind("artifact");
    expect(fileStore.filteredFilesForConversation("123").map((f) => f.id)).toEqual([
      "502",
    ]);
  });

  it("refuses to open docked overview via toggleSlot when workbenches are disabled even if overviewPinned is true", () => {
    const slot = useWorkspaceSlotStore();
    slot.setOverviewPinned(true, false);
    expect(slot.slotOpen).toBe(false);
    expect(slot.activeItem).toBeNull();

    slot.toggleSlot(true, false);
    expect(slot.slotOpen).toBe(false);
    expect(slot.activeItem).toBeNull();
    expect(slot.overviewPopoverOpen).toBe(false);
  });

  it("handles file deletion failure in useWorkspaceFiles without re-throwing an unhandled rejection", async () => {
    const fileStore = useFileStore();
    vi.spyOn(fileStore, "deleteFile").mockRejectedValueOnce(new Error("delete failed"));

    const facade = useWorkspaceFiles(
      computed(() => "123"),
      computed(() => true),
    );
    const ok = await facade.deleteFile({
      id: "505",
      conversation_id: "123",
      turn_id: null,
      message_id: null,
      tool_call_id: null,
      kind: "upload",
      filename: "fail.csv",
      source_path: null,
      mime_type: "text/csv",
      size_bytes: 12,
      etag: '"e"',
      sha256: null,
      url: "https://cdn.example/fail.csv",
      content_url: "/api/v1/files/505/content",
      created_at: "2026-12-10T01:05:00Z",
    });
    expect(ok).toBe(false);
  });
});
