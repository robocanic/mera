import { computed, onBeforeUnmount, ref, type Ref } from "vue";

import { type FilesApi, apiClient, uploadFileDirect } from "@/api";
import { isSilentError, resolveUserError } from "@/errors";
import type { EntityId, FileSummary } from "@/types";
import { formatBytes } from "@/utils/format";

export type UploadChip = {
  localId: string;
  file: File;
  filename: string;
  mimeType: string;
  sizeBytes: number;
  previewUrl: string | null;
  status: "uploading" | "finalizing" | "ready" | "submitting" | "failed";
  progress: number;
  fileId: EntityId | null;
  summary: FileSummary | null;
  error: string | null;
};

export interface UseComposerAttachmentsOptions {
  readonly storageEnabled: Ref<boolean>;
  readonly maxUploadBytes: Ref<number>;
  readonly maxAttachments: Ref<number>;
  readonly onError: (message: string | null) => void;
  readonly client?: FilesApi;
}

function createImagePreviewUrl(file: File): string | null {
  if (!file.type.toLowerCase().startsWith("image/")) {
    return null;
  }
  if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
    return null;
  }
  try {
    return URL.createObjectURL(file);
  } catch {
    return null;
  }
}

function revokeChipPreview(chip: UploadChip | undefined): void {
  if (
    chip?.previewUrl !== null &&
    chip?.previewUrl !== undefined &&
    typeof URL !== "undefined" &&
    typeof URL.revokeObjectURL === "function"
  ) {
    URL.revokeObjectURL(chip.previewUrl);
  }
}

export function useComposerAttachments(options: UseComposerAttachmentsOptions) {
  const client = options.client ?? apiClient;
  const chips = ref<UploadChip[]>([]);
  const abortControllers = new Map<string, AbortController>();
  let localChipSeq = 0;

  const hasUploadingChips = computed(() =>
    chips.value.some(
      (chip) => chip.status === "uploading" || chip.status === "finalizing",
    ),
  );
  const hasFailedChips = computed(() =>
    chips.value.some((chip) => chip.status === "failed"),
  );
  const readyFileIds = computed<readonly EntityId[]>(() =>
    chips.value
      .filter(
        (chip): chip is UploadChip & { summary: FileSummary } =>
          chip.status === "ready" && chip.summary !== null,
      )
      .map((chip) => chip.summary.id),
  );

  function updateChip(
    localId: string,
    updater: (chip: UploadChip) => UploadChip,
  ): void {
    chips.value = chips.value.map((chip) =>
      chip.localId === localId ? updater(chip) : chip,
    );
  }

  async function startChipUpload(localId: string): Promise<void> {
    const target = chips.value.find((chip) => chip.localId === localId);
    if (target === undefined) {
      return;
    }
    const controller = new AbortController();
    abortControllers.set(localId, controller);
    updateChip(localId, (chip) => ({
      ...chip,
      status: "uploading",
      progress: 0,
      error: null,
    }));

    try {
      const summary = await uploadFileDirect(target.file, client, {
        signal: controller.signal,
        onFileIdAssigned: (fileId) => {
          updateChip(localId, (chip) => ({ ...chip, fileId }));
        },
        onProgress: (percent) => {
          updateChip(localId, (chip) => ({
            ...chip,
            progress: Math.min(99, percent),
          }));
        },
        onPhaseChange: (phase) => {
          if (phase === "finalizing") {
            updateChip(localId, (chip) => ({
              ...chip,
              status: "finalizing",
              progress: 100,
            }));
          }
        },
      });
      if (abortControllers.get(localId) !== controller) {
        return;
      }
      updateChip(localId, (chip) => ({
        ...chip,
        status: "ready",
        progress: 100,
        fileId: summary.id,
        summary,
        error: null,
      }));
    } catch (error: unknown) {
      if (controller.signal.aborted || isSilentError(error)) {
        return;
      }
      const resolved = resolveUserError(error, "file_upload");
      options.onError(`「${target.filename}」${resolved.message}`);
      updateChip(localId, (chip) => ({
        ...chip,
        status: "failed",
        error: resolved.message,
      }));
    } finally {
      if (abortControllers.get(localId) === controller) {
        abortControllers.delete(localId);
      }
    }
  }

  function addFiles(incoming: readonly File[]): void {
    if (!options.storageEnabled.value) {
      return;
    }
    options.onError(null);
    for (const file of incoming) {
      if (chips.value.length >= options.maxAttachments.value) {
        options.onError(
          `单条消息最多可附带 ${options.maxAttachments.value} 个文件。`,
        );
        break;
      }
      if (file.size > options.maxUploadBytes.value) {
        options.onError(
          `「${file.name}」超过单文件 ${formatBytes(options.maxUploadBytes.value)} 上限。`,
        );
        continue;
      }
      const localId = `upload-chip-${++localChipSeq}`;
      const chip: UploadChip = {
        localId,
        file,
        filename: file.name || "file",
        mimeType: file.type || "",
        sizeBytes: file.size,
        previewUrl: createImagePreviewUrl(file),
        status: "uploading",
        progress: 0,
        fileId: null,
        summary: null,
        error: null,
      };
      chips.value = [...chips.value, chip];
      void startChipUpload(localId);
    }
  }

  function retryChip(localId: string): void {
    options.onError(null);
    void startChipUpload(localId);
  }

  function removeChip(localId: string): void {
    const target = chips.value.find((chip) => chip.localId === localId);
    const controller = abortControllers.get(localId);
    if (controller !== undefined) {
      abortControllers.delete(localId);
      controller.abort();
    }
    revokeChipPreview(target);
    chips.value = chips.value.filter((chip) => chip.localId !== localId);
    if (target?.status === "ready" && target.summary !== null) {
      void client.deleteFile(target.summary.id).catch(() => undefined);
    }
    if (!chips.value.some((chip) => chip.status === "failed")) {
      options.onError(null);
    }
  }

  function hasPendingAttachments(): boolean {
    return chips.value.some(
      (chip) =>
        chip.status === "uploading" ||
        chip.status === "finalizing" ||
        chip.status === "ready",
    );
  }

  function hasActiveUploads(): boolean {
    return hasUploadingChips.value;
  }

  function cancelPendingUploads(): void {
    for (const controller of abortControllers.values()) {
      controller.abort();
    }
    abortControllers.clear();
    for (const chip of chips.value) {
      revokeChipPreview(chip);
      if (chip.status === "ready" && chip.summary !== null) {
        void client.deleteFile(chip.summary.id).catch(() => undefined);
      }
    }
    chips.value = [];
    options.onError(null);
  }

  function removeUploadedFile(fileId: EntityId): void {
    const matching = chips.value.filter(
      (chip) => chip.fileId === fileId || chip.summary?.id === fileId,
    );
    if (matching.length === 0) {
      return;
    }
    for (const chip of matching) {
      revokeChipPreview(chip);
      const controller = abortControllers.get(chip.localId);
      if (controller !== undefined) {
        abortControllers.delete(chip.localId);
        controller.abort();
      }
    }
    chips.value = chips.value.filter(
      (chip) => chip.fileId !== fileId && chip.summary?.id !== fileId,
    );
  }

  function markSubmitting(): void {
    chips.value = chips.value.map((chip) =>
      chip.status === "ready" ? { ...chip, status: "submitting" } : chip,
    );
  }

  function revertSubmitting(): void {
    chips.value = chips.value.map((chip) =>
      chip.status === "submitting" ? { ...chip, status: "ready" } : chip,
    );
  }

  function clearSubmitted(): void {
    for (const chip of chips.value) {
      if (chip.status === "submitting") {
        revokeChipPreview(chip);
      }
    }
    chips.value = chips.value.filter((chip) => chip.status !== "submitting");
  }

  onBeforeUnmount(() => {
    cancelPendingUploads();
  });

  return {
    chips,
    hasUploadingChips,
    hasFailedChips,
    readyFileIds,
    hasPendingAttachments,
    hasActiveUploads,
    addFiles,
    retryChip,
    removeChip,
    removeUploadedFile,
    cancelPendingUploads,
    markSubmitting,
    revertSubmitting,
    clearSubmitted,
  };
}
