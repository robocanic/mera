<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import {
  AlertCircle,
  ArrowUp,
  Loader2,
  Paperclip,
  RotateCw,
  X,
} from "@lucide/vue";
import type { XSender as XSenderComponent } from "vue-element-plus-x";

import { apiClient, uploadFileDirect } from "@/api";
import { isSilentError, resolveUserError } from "@/errors";
import type { EntityId, FileSummary } from "@/types";

import { submitComposerDraft } from "./composer";

type XSenderInstance = InstanceType<typeof XSenderComponent>;

type UploadChip = {
  localId: string;
  file: File;
  filename: string;
  sizeBytes: number;
  status: "uploading" | "ready" | "submitting" | "failed";
  progress: number;
  fileId: EntityId | null;
  summary: FileSummary | null;
  error: string | null;
};

const props = withDefaults(
  defineProps<{
    disabled: boolean;
    loading: boolean;
    maxLength: number;
    placeholder?: string;
    storageEnabled?: boolean;
    maxUploadBytes?: number;
    maxAttachments?: number;
    onSend: (
      content: string,
      fileIds?: readonly EntityId[],
    ) => Promise<void>;
  }>(),
  {
    placeholder: "给麦芽发送消息",
    storageEnabled: false,
    maxUploadBytes: 536_870_912,
    maxAttachments: 10,
  },
);

const emit = defineEmits<{
  previewFile: [file: FileSummary];
}>();

const sender = ref<XSenderInstance | null>(null);
const composer = ref<HTMLDivElement | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);
const draft = ref("");
const validationError = ref<string | null>(null);
const isDragActive = ref(false);
const chips = ref<UploadChip[]>([]);

let localChipSeq = 0;
const abortControllers = new Map<string, AbortController>();

const remaining = computed(() => Math.max(props.maxLength - draft.value.length, 0));
const showRemainingCount = computed(
  () => draft.value.length >= Math.floor(props.maxLength * 0.8),
);
const hasUploadingChips = computed(() =>
  chips.value.some((chip) => chip.status === "uploading"),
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
const sendDisabled = computed(
  () =>
    props.disabled ||
    props.loading ||
    hasUploadingChips.value ||
    hasFailedChips.value ||
    (draft.value.trim().length === 0 && readyFileIds.value.length === 0),
);
const senderStyle: Partial<CSSStyleDeclaration> = {
  minHeight: "2.25rem",
};

function syncDraft(): void {
  draft.value = sender.value?.getModelValue().text ?? "";
  if (
    (draft.value.trim().length > 0 || readyFileIds.value.length > 0) &&
    draft.value.length <= props.maxLength
  ) {
    validationError.value = null;
  }
}

function formatByteLimit(bytes: number): string {
  if (bytes >= 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
  }
  return `${Math.round(bytes / (1024 * 1024))} MB`;
}

function triggerFilePicker(): void {
  if (!props.storageEnabled || props.disabled) {
    return;
  }
  fileInput.value?.click();
}

function handleFileInputChange(event: Event): void {
  const input = event.target as HTMLInputElement | null;
  const selected = input?.files;
  if (selected && selected.length > 0) {
    addFiles(Array.from(selected));
  }
  if (input !== null) {
    input.value = "";
  }
}

function handleDrop(event: DragEvent): void {
  isDragActive.value = false;
  if (!props.storageEnabled || props.disabled) {
    return;
  }
  const dropped = event.dataTransfer?.files;
  if (dropped && dropped.length > 0) {
    addFiles(Array.from(dropped));
  }
}

function handlePaste(event: ClipboardEvent): void {
  if (!props.storageEnabled || props.disabled) {
    return;
  }
  const pastedFiles = event.clipboardData?.files;
  if (pastedFiles && pastedFiles.length > 0) {
    addFiles(Array.from(pastedFiles));
  }
}

function addFiles(incoming: readonly File[]): void {
  if (!props.storageEnabled) {
    return;
  }
  validationError.value = null;
  for (const file of incoming) {
    if (chips.value.length >= props.maxAttachments) {
      validationError.value = `单条消息最多可附带 ${props.maxAttachments} 个文件。`;
      break;
    }
    if (file.size > props.maxUploadBytes) {
      validationError.value = `「${file.name}」超过单文件 ${formatByteLimit(props.maxUploadBytes)} 上限。`;
      continue;
    }
    const localId = `upload-chip-${++localChipSeq}`;
    const chip: UploadChip = {
      localId,
      file,
      filename: file.name || "file",
      sizeBytes: file.size,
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
    const summary = await uploadFileDirect(target.file, apiClient, {
      signal: controller.signal,
      onFileIdAssigned: (fileId) => {
        updateChip(localId, (chip) => ({ ...chip, fileId }));
      },
      onProgress: (percent) => {
        updateChip(localId, (chip) => ({ ...chip, progress: percent }));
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

function retryChip(localId: string): void {
  void startChipUpload(localId);
}

function removeChip(localId: string): void {
  const target = chips.value.find((chip) => chip.localId === localId);
  const controller = abortControllers.get(localId);
  if (controller !== undefined) {
    abortControllers.delete(localId);
    controller.abort();
  }
  chips.value = chips.value.filter((chip) => chip.localId !== localId);
  if (target?.status === "ready" && target.summary !== null) {
    void apiClient.deleteFile(target.summary.id).catch(() => undefined);
  }
}

function cancelPendingUploads(): void {
  for (const controller of abortControllers.values()) {
    controller.abort();
  }
  abortControllers.clear();
  for (const chip of chips.value) {
    if (chip.status === "ready" && chip.summary !== null) {
      void apiClient.deleteFile(chip.summary.id).catch(() => undefined);
    }
  }
  chips.value = [];
  validationError.value = null;
}

async function submit(): Promise<void> {
  syncDraft();
  if (hasUploadingChips.value) {
    validationError.value = "请等待文件上传完成后再发送。";
    return;
  }
  if (hasFailedChips.value) {
    validationError.value = "请先重试或移除上传失败的文件。";
    return;
  }
  const fileIds = readyFileIds.value;
  if (fileIds.length > 0) {
    chips.value = chips.value.map((chip) =>
      chip.status === "ready" ? { ...chip, status: "submitting" } : chip,
    );
  }
  const result = await submitComposerDraft(
    draft.value,
    props.maxLength,
    props.disabled || props.loading,
    (content) =>
      fileIds.length > 0 ? props.onSend(content, fileIds) : props.onSend(content),
    fileIds.length > 0,
  );
  validationError.value = result.error;
  if (result.clearDraft) {
    sender.value?.clear();
    draft.value = "";
    chips.value = [];
  } else if (fileIds.length > 0) {
    chips.value = chips.value.map((chip) =>
      chip.status === "submitting" ? { ...chip, status: "ready" } : chip,
    );
  }
}

function focus(): void {
  const editor = composer.value?.querySelector<HTMLElement>(
    '[contenteditable="true"]',
  );
  editor?.focus();
}

async function applySenderAccessibility(): Promise<void> {
  await nextTick();
  const editor = composer.value?.querySelector<HTMLElement>(
    '[contenteditable="true"]',
  );
  editor?.setAttribute("role", "textbox");
  editor?.setAttribute("aria-label", props.placeholder);
  editor?.setAttribute("aria-multiline", "true");
}

onMounted(() => {
  void applySenderAccessibility();
});

onBeforeUnmount(() => {
  cancelPendingUploads();
});

watch(
  () => [props.disabled, props.loading, props.placeholder] as const,
  ([disabled]) => {
    if (!disabled) {
      validationError.value = null;
    }
    void applySenderAccessibility();
  },
);

defineExpose({ focus, cancelPendingUploads, addFiles });
</script>

<template>
  <div
    ref="composer"
    class="chat-composer"
    :class="{ 'chat-composer--drag-active': isDragActive }"
    data-testid="composer"
    @dragover.prevent="isDragActive = props.storageEnabled && !props.disabled"
    @dragleave.self="isDragActive = false"
    @drop.prevent="handleDrop"
    @paste="handlePaste"
  >
    <input
      v-if="props.storageEnabled"
      ref="fileInput"
      type="file"
      multiple
      class="visually-hidden"
      data-testid="composer-file-input"
      @change="handleFileInputChange"
    />

    <div
      v-if="chips.length > 0"
      class="chat-composer__chips"
      aria-label="已添加的附件"
      data-testid="composer-upload-chips"
    >
      <div
        v-for="chip in chips"
        :key="chip.localId"
        class="upload-chip"
        :class="`upload-chip--${chip.status}`"
        data-testid="upload-chip"
      >
        <button
          v-if="chip.status === 'ready' && chip.summary !== null"
          type="button"
          class="upload-chip__main"
          :title="chip.filename"
          @click="emit('previewFile', chip.summary)"
        >
          <span class="upload-chip__name">{{ chip.filename }}</span>
        </button>
        <div v-else class="upload-chip__main">
          <Loader2
            v-if="chip.status === 'uploading'"
            class="upload-chip__spinner"
            :size="13"
            :stroke-width="2"
            aria-hidden="true"
          />
          <AlertCircle
            v-else
            class="upload-chip__error-icon"
            :size="13"
            :stroke-width="2"
            aria-hidden="true"
          />
          <span class="upload-chip__name" :title="chip.filename">{{ chip.filename }}</span>
          <span
            v-if="chip.status === 'uploading'"
            class="upload-chip__percent"
            data-testid="upload-chip-progress"
          >
            {{ chip.progress }}%
          </span>
          <span v-else-if="chip.error" class="upload-chip__error-text" role="alert">
            {{ chip.error }}
          </span>
        </div>

        <button
          v-if="chip.status === 'failed'"
          type="button"
          class="upload-chip__btn"
          aria-label="重试上传"
          title="重试上传"
          @click="retryChip(chip.localId)"
        >
          <RotateCw :size="12" :stroke-width="2" aria-hidden="true" />
        </button>
        <button
          type="button"
          class="upload-chip__btn"
          :aria-label="chip.status === 'uploading' ? '取消上传' : '移除附件'"
          :title="chip.status === 'uploading' ? '取消上传' : '移除附件'"
          data-testid="upload-chip-remove"
          @click="removeChip(chip.localId)"
        >
          <X :size="12" :stroke-width="2" aria-hidden="true" />
        </button>
        <div
          v-if="chip.status === 'uploading'"
          class="upload-chip__progress-track"
          aria-hidden="true"
        >
          <div
            class="upload-chip__progress-fill"
            :style="{ width: `${chip.progress}%` }"
          ></div>
        </div>
      </div>
    </div>

    <XSender
      ref="sender"
      :disabled="props.disabled"
      :loading="props.loading"
      :max-length="props.maxLength"
      :placeholder="props.placeholder"
      variant="updown"
      submit-type="enter"
      :custom-style="senderStyle"
      :clearable="false"
      :tip-config="false"
      @change="syncDraft"
      @submit="submit"
    >
      <template #action-list>
        <div class="chat-composer__bar">
          <div class="chat-composer__bar-left">
            <button
              v-if="props.storageEnabled"
              type="button"
              class="icon-button chat-composer__attach"
              :disabled="props.disabled"
              aria-label="上传附件"
              title="上传附件（支持拖拽或粘贴）"
              data-testid="composer-attach"
              @click="triggerFilePicker"
            >
              <Paperclip :size="16" :stroke-width="1.8" aria-hidden="true" />
            </button>
            <p v-if="validationError" class="chat-composer__error" role="alert">
              {{ validationError }}
            </p>
            <span v-else class="chat-composer__hint">
              Enter 发送 · Shift + Enter 换行
            </span>
          </div>
          <div class="chat-composer__bar-right">
            <span
              v-if="showRemainingCount"
              class="chat-composer__count"
              aria-live="off"
            >
              还可输入 {{ remaining }} 字
            </span>
            <button
              type="button"
              class="chat-composer__send"
              :disabled="sendDisabled"
              aria-label="发送消息"
              data-testid="composer-send"
              @click="submit"
            >
              <span>{{ props.loading ? "发送中" : "发送" }}</span>
              <Loader2
                v-if="props.loading"
                class="chat-composer__send-spinner"
                :size="14"
                :stroke-width="2"
                aria-hidden="true"
              />
              <ArrowUp
                v-else
                class="chat-composer__send-arrow"
                :size="14"
                :stroke-width="2"
                aria-hidden="true"
              />
            </button>
          </div>
        </div>
      </template>
    </XSender>
  </div>
</template>
