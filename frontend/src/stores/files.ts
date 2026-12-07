import { defineStore } from "pinia";

import { type ApiClient, apiClient } from "@/api";
import { resolveUserError } from "@/errors";
import type { EntityId, FileKind, FileSummary, OpaqueCursor } from "@/types";

export type FileFilterKind = "all" | FileKind;

type ConversationFilesBucket = {
  items: FileSummary[];
  nextCursor: OpaqueCursor | null;
  loading: boolean;
  loadingMore: boolean;
  loaded: boolean;
  error: string | null;
  requestVersion: number;
};

type FileStoreState = {
  byConversation: Record<EntityId, ConversationFilesBucket>;
  inspectorOpen: boolean;
  selectedFileId: EntityId | null;
  selectedFileSnapshot: FileSummary | null;
  filterKind: FileFilterKind;
};

function createEmptyBucket(): ConversationFilesBucket {
  return {
    items: [],
    nextCursor: null,
    loading: false,
    loadingMore: false,
    loaded: false,
    error: null,
    requestVersion: 0,
  };
}

function compareFilesDesc(left: FileSummary, right: FileSummary): number {
  if (left.id.length !== right.id.length) {
    return right.id.length - left.id.length;
  }
  return right.id.localeCompare(left.id);
}

function mergeFiles(
  existing: readonly FileSummary[],
  incoming: readonly FileSummary[],
): FileSummary[] {
  const byId = new Map<EntityId, FileSummary>();
  for (const item of existing) {
    byId.set(item.id, item);
  }
  for (const item of incoming) {
    byId.set(item.id, item);
  }
  return [...byId.values()].sort(compareFilesDesc);
}

export const useFileStore = defineStore("files", {
  state: (): FileStoreState => ({
    byConversation: {},
    inspectorOpen: false,
    selectedFileId: null,
    selectedFileSnapshot: null,
    filterKind: "all",
  }),
  getters: {
    filesForConversation:
      (state) =>
      (conversationId: EntityId | null): readonly FileSummary[] =>
        conversationId === null
          ? []
          : state.byConversation[conversationId]?.items ?? [],
    filteredFilesForConversation:
      (state) =>
      (conversationId: EntityId | null): readonly FileSummary[] => {
        if (conversationId === null) {
          return [];
        }
        const items = state.byConversation[conversationId]?.items ?? [];
        if (state.filterKind === "all") {
          return items;
        }
        return items.filter((item) => item.kind === state.filterKind);
      },
    hasMoreForConversation:
      (state) =>
      (conversationId: EntityId | null): boolean =>
        conversationId !== null &&
        (state.byConversation[conversationId]?.nextCursor ?? null) !== null,
    isLoadingForConversation:
      (state) =>
      (conversationId: EntityId | null): boolean =>
        conversationId !== null &&
        (state.byConversation[conversationId]?.loading ?? false),
    isLoadingMoreForConversation:
      (state) =>
      (conversationId: EntityId | null): boolean =>
        conversationId !== null &&
        (state.byConversation[conversationId]?.loadingMore ?? false),
    errorForConversation:
      (state) =>
      (conversationId: EntityId | null): string | null =>
        conversationId === null
          ? null
          : state.byConversation[conversationId]?.error ?? null,
    selectedFile(state): FileSummary | null {
      if (state.selectedFileId === null) {
        return null;
      }
      for (const bucket of Object.values(state.byConversation)) {
        const match = bucket.items.find((item) => item.id === state.selectedFileId);
        if (match !== undefined) {
          return match;
        }
      }
      return state.selectedFileSnapshot?.id === state.selectedFileId
        ? state.selectedFileSnapshot
        : null;
    },
  },
  actions: {
    ensureBucket(conversationId: EntityId): ConversationFilesBucket {
      const existing = this.byConversation[conversationId];
      if (existing !== undefined) {
        return existing;
      }
      const created = createEmptyBucket();
      this.byConversation[conversationId] = created;
      return created;
    },
    async loadForConversation(
      conversationId: EntityId,
      client: ApiClient = apiClient,
    ): Promise<readonly FileSummary[]> {
      const bucket = this.ensureBucket(conversationId);
      const version = ++bucket.requestVersion;
      bucket.loading = true;
      bucket.error = null;
      try {
        const page = await client.listConversationFiles(conversationId, {
          limit: 50,
        });
        const current = this.byConversation[conversationId];
        if (current === undefined || current.requestVersion !== version) {
          return current?.items ?? [];
        }
        current.items = mergeFiles([], page.items);
        current.nextCursor = page.next_cursor;
        current.loaded = true;
        return current.items;
      } catch (error: unknown) {
        const current = this.byConversation[conversationId];
        if (current !== undefined && current.requestVersion === version) {
          current.error = resolveUserError(error, "file_list").message;
        }
        throw error;
      } finally {
        const current = this.byConversation[conversationId];
        if (current !== undefined && current.requestVersion === version) {
          current.loading = false;
        }
      }
    },
    async loadMore(
      conversationId: EntityId,
      client: ApiClient = apiClient,
    ): Promise<void> {
      const bucket = this.byConversation[conversationId];
      if (
        bucket === undefined ||
        bucket.nextCursor === null ||
        bucket.loading ||
        bucket.loadingMore
      ) {
        return;
      }
      const version = bucket.requestVersion;
      const cursor = bucket.nextCursor;
      bucket.loadingMore = true;
      bucket.error = null;
      try {
        const page = await client.listConversationFiles(conversationId, {
          cursor,
          limit: 50,
        });
        const current = this.byConversation[conversationId];
        if (current === undefined || current.requestVersion !== version) {
          return;
        }
        current.items = mergeFiles(current.items, page.items);
        current.nextCursor = page.next_cursor;
      } catch (error: unknown) {
        const current = this.byConversation[conversationId];
        if (current !== undefined && current.requestVersion === version) {
          current.error = resolveUserError(error, "file_list").message;
        }
        throw error;
      } finally {
        const current = this.byConversation[conversationId];
        if (current !== undefined && current.requestVersion === version) {
          current.loadingMore = false;
        }
      }
    },
    upsertFile(conversationId: EntityId, file: FileSummary): void {
      const bucket = this.ensureBucket(conversationId);
      bucket.items = mergeFiles(bucket.items, [file]);
      if (this.selectedFileId === file.id) {
        this.selectedFileSnapshot = file;
      }
    },
    openPreview(file: FileSummary): void {
      if (file.conversation_id !== null) {
        this.upsertFile(file.conversation_id, file);
      }
      this.selectedFileId = file.id;
      this.selectedFileSnapshot = file;
      this.inspectorOpen = true;
    },
    selectFile(file: FileSummary | null): void {
      this.selectedFileId = file?.id ?? null;
      this.selectedFileSnapshot = file;
    },
    toggleInspector(open?: boolean): void {
      this.inspectorOpen = open ?? !this.inspectorOpen;
    },
    closeInspector(): void {
      this.inspectorOpen = false;
    },
    setFilterKind(kind: FileFilterKind): void {
      this.filterKind = kind;
    },
    async deleteFile(
      fileId: EntityId,
      conversationId: EntityId | null = null,
      client: ApiClient = apiClient,
    ): Promise<void> {
      await client.deleteFile(fileId);
      if (conversationId !== null) {
        const bucket = this.byConversation[conversationId];
        if (bucket !== undefined) {
          bucket.items = bucket.items.filter((item) => item.id !== fileId);
        }
      } else {
        for (const bucket of Object.values(this.byConversation)) {
          bucket.items = bucket.items.filter((item) => item.id !== fileId);
        }
      }
      if (this.selectedFileId === fileId) {
        this.selectedFileId = null;
        this.selectedFileSnapshot = null;
      }
    },
    clearConversation(conversationId: EntityId): void {
      const bucket = this.byConversation[conversationId];
      if (bucket !== undefined) {
        bucket.requestVersion += 1;
        if (
          this.selectedFileId !== null &&
          bucket.items.some((item) => item.id === this.selectedFileId)
        ) {
          this.selectedFileId = null;
          this.selectedFileSnapshot = null;
        }
      }
      delete this.byConversation[conversationId];
    },
    resetSelection(): void {
      this.selectedFileId = null;
      this.selectedFileSnapshot = null;
      this.inspectorOpen = false;
    },
    resetAll(): void {
      for (const bucket of Object.values(this.byConversation)) {
        bucket.requestVersion += 1;
      }
      this.byConversation = {};
      this.inspectorOpen = false;
      this.selectedFileId = null;
      this.selectedFileSnapshot = null;
      this.filterKind = "all";
    },
  },
});
