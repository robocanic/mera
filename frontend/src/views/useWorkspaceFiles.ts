import { computed, type ComputedRef } from "vue";

import { notifyError } from "@/errors";
import {
  type FileFilterCounts,
  type FileFilterKind,
  useFileStore,
  useTurnStore,
  useWorkspaceSlotStore,
} from "@/stores";
import type { EntityId, FileSummary } from "@/types";

export type WorkspaceFilesFacade = Readonly<{
  files: ComputedRef<readonly FileSummary[]>;
  filteredFiles: ComputedRef<readonly FileSummary[]>;
  fileCounts: ComputedRef<FileFilterCounts>;
  loadingFiles: ComputedRef<boolean>;
  hasMoreFiles: ComputedRef<boolean>;
  loadingMoreFiles: ComputedRef<boolean>;
  filesError: ComputedRef<string | null>;
  fileFilterKind: ComputedRef<FileFilterKind>;
  selectedFile: ComputedRef<FileSummary | null>;
  ensureLoaded: () => void;
  openFilePreview: (file: FileSummary) => void;
  setFileFilterKind: (kind: FileFilterKind) => void;
  loadMoreFiles: () => Promise<void>;
  reloadFiles: () => Promise<void>;
  deleteFile: (file: FileSummary) => Promise<boolean>;
}>;

export function useWorkspaceFiles(
  currentId: ComputedRef<EntityId | null>,
  storageEnabled: ComputedRef<boolean>,
): WorkspaceFilesFacade {
  const fileStore = useFileStore();
  const slotStore = useWorkspaceSlotStore();
  const turnStore = useTurnStore();

  const files = computed<readonly FileSummary[]>(() =>
    fileStore.filesForConversation(currentId.value),
  );
  const fileCounts = computed<FileFilterCounts>(() =>
    fileStore.countsForConversation(currentId.value),
  );
  const filteredFiles = computed<readonly FileSummary[]>(() =>
    fileStore.filteredFilesForConversation(currentId.value),
  );
  const loadingFiles = computed(() =>
    fileStore.isLoadingForConversation(currentId.value),
  );
  const hasMoreFiles = computed(() =>
    fileStore.hasMoreForConversation(currentId.value),
  );
  const loadingMoreFiles = computed(() =>
    fileStore.isLoadingMoreForConversation(currentId.value),
  );
  const filesError = computed(() =>
    fileStore.errorForConversation(currentId.value),
  );
  const fileFilterKind = computed(() => fileStore.filterKind);

  const selectedFile = computed<FileSummary | null>(() => {
    const fileId =
      slotStore.activeItem?.kind === "file"
        ? slotStore.activeItem.id
        : slotStore.lastDetailItem?.kind === "file"
          ? slotStore.lastDetailItem.id
          : null;
    return fileStore.getFileById(fileId);
  });

  function ensureLoaded(): void {
    const id = currentId.value;
    if (
      id !== null &&
      storageEnabled.value &&
      !fileStore.byConversation[id]?.loaded &&
      !fileStore.byConversation[id]?.loading
    ) {
      void fileStore.loadForConversation(id).catch(() => undefined);
    }
  }

  function openFilePreview(file: FileSummary): void {
    fileStore.rememberSnapshot(file);
    slotStore.openFile(file.id);
    ensureLoaded();
  }

  function setFileFilterKind(kind: FileFilterKind): void {
    fileStore.setFilterKind(kind);
  }

  async function loadMoreFiles(): Promise<void> {
    const id = currentId.value;
    if (id === null) {
      return;
    }
    try {
      await fileStore.loadMore(id);
    } catch (error: unknown) {
      notifyError(error, "file_list");
    }
  }

  async function reloadFiles(): Promise<void> {
    const id = currentId.value;
    if (id === null || !storageEnabled.value) {
      return;
    }
    try {
      await fileStore.loadForConversation(id);
    } catch (error: unknown) {
      notifyError(error, "file_list");
    }
  }

  async function deleteFile(file: FileSummary): Promise<boolean> {
    const convId = file.conversation_id ?? currentId.value;
    try {
      await fileStore.deleteFile(file.id, convId);
      slotStore.handleFileDeleted(file.id);
      if (convId !== null) {
        turnStore.removeFileFromConversation(convId, file.id);
      }
      return true;
    } catch (error: unknown) {
      notifyError(error, "file_delete");
      return false;
    }
  }

  return {
    files,
    filteredFiles,
    fileCounts,
    loadingFiles,
    hasMoreFiles,
    loadingMoreFiles,
    filesError,
    fileFilterKind,
    selectedFile,
    ensureLoaded,
    openFilePreview,
    setFileFilterKind,
    loadMoreFiles,
    reloadFiles,
    deleteFile,
  };
}
