import { defineStore } from "pinia";

import { type ApiClient, apiClient } from "@/api";
import {
  clearAllPreviewCache,
  clearPreviewCacheForFile,
} from "@/components/preview/preview-cache";
import { resolveUserError } from "@/errors";
import type { EntityId, FileKind, FileSummary, OpaqueCursor } from "@/types";

export const MAX_CACHED_FILE_CONVERSATIONS = 10;

export type FileFilterKind = "all" | FileKind;

export type FileFilterCounts = Readonly<{
  all: number;
  artifact: number;
  upload: number;
}>;

export type LoadConversationFilesOptions = Readonly<{
  kind?: FileFilterKind;
}>;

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
  accessOrder: EntityId[];
  snapshotsById: Record<EntityId, FileSummary>;
  filterKind: FileFilterKind;
  lastDeletedFileId: EntityId | null;
  deletedEventSeq: number;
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
    accessOrder: [],
    snapshotsById: {},
    filterKind: "all",
    lastDeletedFileId: null,
    deletedEventSeq: 0,
  }),
  getters: {
    filesForConversation:
      (state) =>
      (conversationId: EntityId | null): readonly FileSummary[] =>
        conversationId === null
          ? []
          : state.byConversation[conversationId]?.items ?? [],
    countsForConversation:
      (state) =>
      (conversationId: EntityId | null): FileFilterCounts => {
        const items =
          conversationId === null
            ? []
            : state.byConversation[conversationId]?.items ?? [];
        let artifact = 0;
        let upload = 0;
        for (const item of items) {
          if (item.kind === "artifact") {
            artifact += 1;
          } else {
            upload += 1;
          }
        }
        return {
          all: items.length,
          artifact,
          upload,
        };
      },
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
    getFileById:
      (state) =>
      (fileId: EntityId | null): FileSummary | null => {
        if (fileId === null) {
          return null;
        }
        for (const bucket of Object.values(state.byConversation)) {
          const match = bucket.items.find((item) => item.id === fileId);
          if (match !== undefined) {
            return match;
          }
        }
        return state.snapshotsById[fileId] ?? null;
      },
  },
  actions: {
    touchConversation(conversationId: EntityId): void {
      this.accessOrder = [
        ...this.accessOrder.filter((id) => id !== conversationId),
        conversationId,
      ];
    },
    evictIfNeeded(protectedConversationId: EntityId): void {
      const cachedIds = Object.keys(this.byConversation);
      if (cachedIds.length <= MAX_CACHED_FILE_CONVERSATIONS) {
        return;
      }
      let remaining = cachedIds.length;
      const nextOrder: EntityId[] = [];
      for (const id of this.accessOrder) {
        const bucket = this.byConversation[id];
        if (bucket === undefined) {
          continue;
        }
        const isProtected =
          id === protectedConversationId || bucket.loading || bucket.loadingMore;
        if (remaining > MAX_CACHED_FILE_CONVERSATIONS && !isProtected) {
          bucket.requestVersion += 1;
          for (const item of bucket.items) {
            delete this.snapshotsById[item.id];
          }
          delete this.byConversation[id];
          remaining -= 1;
          continue;
        }
        nextOrder.push(id);
      }
      this.accessOrder = nextOrder;
    },
    ensureBucket(conversationId: EntityId): ConversationFilesBucket {
      const existing = this.byConversation[conversationId];
      if (existing !== undefined) {
        this.touchConversation(conversationId);
        return existing;
      }
      const created = createEmptyBucket();
      this.byConversation[conversationId] = created;
      this.touchConversation(conversationId);
      this.evictIfNeeded(conversationId);
      return created;
    },
    rememberSnapshot(file: FileSummary): void {
      this.snapshotsById[file.id] = file;
      if (file.conversation_id !== null) {
        this.upsertFile(file.conversation_id, file);
      }
    },
    async loadForConversation(
      conversationId: EntityId,
      client: ApiClient = apiClient,
      options: LoadConversationFilesOptions = {},
    ): Promise<readonly FileSummary[]> {
      const bucket = this.ensureBucket(conversationId);
      const version = ++bucket.requestVersion;
      bucket.loading = true;
      bucket.error = null;
      const query =
        options.kind !== undefined && options.kind !== "all"
          ? { limit: 50, kind: options.kind }
          : { limit: 50 };
      try {
        const page = await client.listConversationFiles(conversationId, query);
        const current = this.byConversation[conversationId];
        if (current === undefined || current.requestVersion !== version) {
          return current?.items ?? [];
        }
        current.items = mergeFiles([], page.items);
        for (const item of page.items) {
          this.snapshotsById[item.id] = item;
        }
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
      this.touchConversation(conversationId);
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
        for (const item of page.items) {
          this.snapshotsById[item.id] = item;
        }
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
      this.snapshotsById[file.id] = file;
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
      delete this.snapshotsById[fileId];
      clearPreviewCacheForFile(fileId);
      this.lastDeletedFileId = fileId;
      this.deletedEventSeq += 1;
    },
    clearConversation(conversationId: EntityId): void {
      const bucket = this.byConversation[conversationId];
      if (bucket !== undefined) {
        bucket.requestVersion += 1;
        for (const item of bucket.items) {
          delete this.snapshotsById[item.id];
          clearPreviewCacheForFile(item.id);
        }
      }
      delete this.byConversation[conversationId];
      this.accessOrder = this.accessOrder.filter((id) => id !== conversationId);
    },
    resetFilter(): void {
      this.filterKind = "all";
    },
    resetAll(): void {
      for (const bucket of Object.values(this.byConversation)) {
        bucket.requestVersion += 1;
      }
      this.byConversation = {};
      this.accessOrder = [];
      this.snapshotsById = {};
      this.filterKind = "all";
      this.lastDeletedFileId = null;
      this.deletedEventSeq = 0;
      clearAllPreviewCache();
    },
  },
});
