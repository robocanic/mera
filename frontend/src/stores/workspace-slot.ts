import { defineStore } from "pinia";

import type { EntityId } from "@/types";

export type WorkspaceDetailSlotItem =
  | Readonly<{ kind: "file"; id: EntityId }>
  | Readonly<{ kind: "todo"; id: string }>
  | Readonly<{ kind: "subagent"; id: string }>
  | Readonly<{ kind: "task"; id: string }>;

export type WorkspaceSlotItem =
  | Readonly<{ kind: "overview"; id: "pinned" }>
  | WorkspaceDetailSlotItem;

export const DEFAULT_OVERVIEW_DOCKED_WIDTH = 368;
export const DEFAULT_DETAIL_SLOT_WIDTH = 520;
export const MIN_SLOT_WIDTH = 320;
export const MAX_SLOT_WIDTH = 760;
const MAX_HISTORY_LENGTH = 20;
const STORAGE_KEY = "mera.workspace-slot.v1";

type PersistedPrefs = {
  overviewPinned: boolean;
  overviewDockedWidth: number;
  detailSlotWidth: number;
};

type WorkspaceSlotState = {
  overviewPopoverOpen: boolean;
  overviewPinned: boolean;
  slotOpen: boolean;
  activeItem: WorkspaceSlotItem | null;
  lastDetailItem: WorkspaceDetailSlotItem | null;
  history: WorkspaceDetailSlotItem[];
  overviewDockedWidth: number;
  detailSlotWidth: number;
  fullscreenFileId: EntityId | null;
  boundConversationId: EntityId | null;
};

function clampWidth(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) {
    return min;
  }
  return Math.max(min, Math.min(max, Math.round(value)));
}

function readPersistedPrefs(): PersistedPrefs {
  const defaults: PersistedPrefs = {
    overviewPinned: false,
    overviewDockedWidth: DEFAULT_OVERVIEW_DOCKED_WIDTH,
    detailSlotWidth: DEFAULT_DETAIL_SLOT_WIDTH,
  };
  if (typeof window === "undefined") {
    return defaults;
  }
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === null) {
      return defaults;
    }
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null) {
      return defaults;
    }
    const record = parsed as Record<string, unknown>;
    return {
      overviewPinned:
        typeof record.overviewPinned === "boolean"
          ? record.overviewPinned
          : defaults.overviewPinned,
      overviewDockedWidth:
        typeof record.overviewDockedWidth === "number"
          ? clampWidth(record.overviewDockedWidth, MIN_SLOT_WIDTH, 520)
          : defaults.overviewDockedWidth,
      detailSlotWidth:
        typeof record.detailSlotWidth === "number"
          ? clampWidth(record.detailSlotWidth, 360, MAX_SLOT_WIDTH)
          : defaults.detailSlotWidth,
    };
  } catch {
    return defaults;
  }
}

function writePersistedPrefs(prefs: PersistedPrefs): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
  } catch {
    // Ignore storage quota or private-browsing failures.
  }
}

function isSameItem(
  left: WorkspaceSlotItem | null,
  right: WorkspaceSlotItem | null,
): boolean {
  if (left === null || right === null) {
    return left === right;
  }
  return left.kind === right.kind && left.id === right.id;
}

export const useWorkspaceSlotStore = defineStore("workspaceSlot", {
  state: (): WorkspaceSlotState => {
    const prefs = readPersistedPrefs();
    return {
      overviewPopoverOpen: false,
      overviewPinned: prefs.overviewPinned,
      slotOpen: false,
      activeItem: null,
      lastDetailItem: null,
      history: [],
      overviewDockedWidth: prefs.overviewDockedWidth,
      detailSlotWidth: prefs.detailSlotWidth,
      fullscreenFileId: null,
      boundConversationId: null,
    };
  },
  getters: {
    activeFileId(state): EntityId | null {
      if (!state.slotOpen || state.activeItem?.kind !== "file") {
        return null;
      }
      return state.activeItem.id;
    },
    currentSlotWidth(state): number {
      return state.activeItem?.kind === "overview"
        ? state.overviewDockedWidth
        : state.detailSlotWidth;
    },
    showDockBar(state): boolean {
      return state.overviewPinned && state.lastDetailItem !== null;
    },
    canGoBack(state): boolean {
      return state.history.length > 0 && state.activeItem?.kind !== "overview";
    },
    hasQuickToggle(state): boolean {
      return state.lastDetailItem !== null || state.overviewPinned;
    },
  },
  actions: {
    persistPrefs(): void {
      writePersistedPrefs({
        overviewPinned: this.overviewPinned,
        overviewDockedWidth: this.overviewDockedWidth,
        detailSlotWidth: this.detailSlotWidth,
      });
    },
    openOverviewPopover(): void {
      if (this.overviewPinned) {
        this.focusDockedOverview();
        return;
      }
      this.overviewPopoverOpen = true;
    },
    closeOverviewPopover(): void {
      this.overviewPopoverOpen = false;
    },
    toggleOverviewPopover(): void {
      if (this.overviewPinned) {
        if (this.slotOpen && this.activeItem?.kind === "overview") {
          this.closeSlot();
        } else {
          this.focusDockedOverview();
        }
        return;
      }
      this.overviewPopoverOpen = !this.overviewPopoverOpen;
    },
    setOverviewPinned(pinned: boolean, hasWorkbenches = true): void {
      this.overviewPinned = pinned;
      this.persistPrefs();
      if (pinned) {
        this.overviewPopoverOpen = false;
        if (hasWorkbenches) {
          this.slotOpen = true;
          this.activeItem = { kind: "overview", id: "pinned" };
        }
      } else if (this.lastDetailItem !== null) {
        this.activeItem = this.lastDetailItem;
      } else {
        this.slotOpen = false;
        this.activeItem = null;
      }
    },
    openSlot(
      item: WorkspaceDetailSlotItem,
      options: { pushHistory?: boolean } = {},
    ): void {
      const shouldPush = options.pushHistory ?? true;
      if (
        shouldPush &&
        this.slotOpen &&
        this.activeItem !== null &&
        this.activeItem.kind !== "overview" &&
        !isSameItem(this.activeItem, item)
      ) {
        this.history = [...this.history, this.activeItem].slice(
          -MAX_HISTORY_LENGTH,
        );
      }
      this.lastDetailItem = item;
      this.activeItem = item;
      this.slotOpen = true;
      if (!this.overviewPinned) {
        this.overviewPopoverOpen = false;
      }
    },
    openFile(
      fileId: EntityId,
      options: { pushHistory?: boolean } = {},
    ): void {
      this.openSlot({ kind: "file", id: fileId }, options);
    },
    closeSlot(): void {
      this.slotOpen = false;
      this.fullscreenFileId = null;
    },
    toggleSlot(open?: boolean, hasWorkbenches = true): void {
      const next = open ?? !this.slotOpen;
      if (!next) {
        this.closeSlot();
        return;
      }
      if (this.activeItem === null) {
        if (this.lastDetailItem !== null) {
          this.activeItem = this.lastDetailItem;
        } else if (this.overviewPinned && hasWorkbenches) {
          this.activeItem = { kind: "overview", id: "pinned" };
        } else if (hasWorkbenches) {
          this.openOverviewPopover();
          return;
        } else {
          return;
        }
      }
      this.slotOpen = true;
    },
    goBack(): void {
      const nextHistory = [...this.history];
      const previous = nextHistory.pop() ?? null;
      this.history = nextHistory;
      if (previous !== null) {
        this.openSlot(previous, { pushHistory: false });
      } else if (this.overviewPinned) {
        this.focusDockedOverview();
      }
    },
    focusDockedOverview(): void {
      this.overviewPopoverOpen = false;
      this.slotOpen = true;
      this.activeItem = { kind: "overview", id: "pinned" };
    },
    focusLastDetail(): void {
      if (this.lastDetailItem === null) {
        return;
      }
      this.slotOpen = true;
      this.activeItem = this.lastDetailItem;
    },
    setSlotWidth(width: number): void {
      if (this.activeItem?.kind === "overview") {
        this.overviewDockedWidth = clampWidth(width, MIN_SLOT_WIDTH, 520);
      } else {
        this.detailSlotWidth = clampWidth(width, 360, MAX_SLOT_WIDTH);
      }
      this.persistPrefs();
    },
    openFullscreenFile(fileId: EntityId): void {
      this.fullscreenFileId = fileId;
    },
    closeFullscreenFile(): void {
      this.fullscreenFileId = null;
    },
    syncConversation(
      conversationId: EntityId | null,
      hasWorkbenches = true,
    ): void {
      if (this.boundConversationId === conversationId) {
        return;
      }
      this.boundConversationId = conversationId;
      this.overviewPopoverOpen = false;
      this.lastDetailItem = null;
      this.history = [];
      this.fullscreenFileId = null;
      if (this.overviewPinned && hasWorkbenches && conversationId !== null) {
        this.activeItem = { kind: "overview", id: "pinned" };
        this.slotOpen = true;
      } else {
        this.activeItem = null;
        this.slotOpen = false;
      }
    },
    handleFileDeleted(fileId: EntityId): void {
      this.history = this.history.filter(
        (item) => !(item.kind === "file" && item.id === fileId),
      );
      if (this.fullscreenFileId === fileId) {
        this.fullscreenFileId = null;
      }
      if (
        this.lastDetailItem?.kind === "file" &&
        this.lastDetailItem.id === fileId
      ) {
        this.lastDetailItem = null;
      }
      if (this.activeItem?.kind === "file" && this.activeItem.id === fileId) {
        const previous = this.history[this.history.length - 1] ?? null;
        if (previous !== null) {
          this.goBack();
        } else if (this.overviewPinned) {
          this.activeItem = { kind: "overview", id: "pinned" };
        } else {
          this.activeItem = null;
          this.slotOpen = false;
        }
      }
    },
    resetAll(): void {
      this.overviewPopoverOpen = false;
      this.slotOpen = false;
      this.activeItem = null;
      this.lastDetailItem = null;
      this.history = [];
      this.fullscreenFileId = null;
      this.boundConversationId = null;
    },
  },
});
