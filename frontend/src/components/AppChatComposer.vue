<script setup lang="ts">
import { computed, nextTick, ref, toRef, watch } from "vue";
import type { Component } from "vue";
import {
  AlertCircle,
  ArrowUp,
  File as FileIcon,
  FileAudio,
  FileCode2,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileVideo,
  Loader2,
  Plus,
  RotateCw,
  X,
} from "@lucide/vue";

import {
  type UploadChip,
  useComposerAttachments,
} from "@/composables/useComposerAttachments";
import type { EntityId, FileSummary } from "@/types";
import { formatBytes } from "@/utils/format";

import { submitComposerDraft } from "./composer";
import {
  type FileVisualCategory,
  getFileExtensionLabel,
  resolveFileVisualCategory,
} from "./preview/resolve-preview";

const MAX_TEXTAREA_HEIGHT_PX = 200;

const props = withDefaults(
  defineProps<{
    disabled: boolean;
    loading: boolean;
    maxLength: number;
    placeholder?: string;
    storageEnabled?: boolean;
    maxUploadBytes?: number;
    maxAttachments?: number;
    conversationKey?: string;
    handleLocalDrop?: boolean;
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
    conversationKey: "__draft__",
    handleLocalDrop: false,
  },
);

const emit = defineEmits<{
  previewFile: [file: FileSummary];
}>();

const composer = ref<HTMLDivElement | null>(null);
const textareaRef = ref<HTMLTextAreaElement | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);
const draft = ref("");
const validationError = ref<string | null>(null);
const isDragActive = ref(false);
const isComposing = ref(false);
const draftByConversation = new Map<string, string>();

const attachments = useComposerAttachments({
  storageEnabled: toRef(props, "storageEnabled"),
  maxUploadBytes: toRef(props, "maxUploadBytes"),
  maxAttachments: toRef(props, "maxAttachments"),
  onError: (message) => {
    validationError.value = message;
  },
});

const {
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
} = attachments;

const remaining = computed(() =>
  Math.max(props.maxLength - draft.value.length, 0),
);
const showRemainingCount = computed(
  () => draft.value.length >= Math.floor(props.maxLength * 0.8),
);
const sendDisabled = computed(
  () =>
    props.disabled ||
    props.loading ||
    hasUploadingChips.value ||
    hasFailedChips.value ||
    (draft.value.trim().length === 0 && readyFileIds.value.length === 0),
);

function resizeTextarea(): void {
  const el = textareaRef.value;
  if (el === null) {
    return;
  }
  el.style.height = "auto";
  const nextHeight = Math.min(el.scrollHeight, MAX_TEXTAREA_HEIGHT_PX);
  el.style.height = `${Math.max(nextHeight, 36)}px`;
  el.style.overflowY =
    el.scrollHeight > MAX_TEXTAREA_HEIGHT_PX ? "auto" : "hidden";
}

function chipExtension(chip: UploadChip): string {
  return getFileExtensionLabel(chip.filename);
}

function chipCategory(chip: UploadChip): FileVisualCategory {
  return resolveFileVisualCategory(
    chip.summary?.mime_type ?? chip.mimeType,
    chip.filename,
  );
}

function chipIconComponent(chip: UploadChip): Component {
  const mime = (chip.summary?.mime_type ?? chip.mimeType).toLowerCase();
  if (mime.startsWith("image/")) {
    return FileImage;
  }
  if (mime.startsWith("video/")) {
    return FileVideo;
  }
  if (mime.startsWith("audio/")) {
    return FileAudio;
  }
  const category = chipCategory(chip);
  if (category === "spreadsheet") {
    return FileSpreadsheet;
  }
  if (category === "code") {
    return FileCode2;
  }
  if (category === "document") {
    return FileText;
  }
  return FileIcon;
}

function handleInput(): void {
  draftByConversation.set(props.conversationKey, draft.value);
  if (
    (draft.value.trim().length > 0 || readyFileIds.value.length > 0) &&
    draft.value.length <= props.maxLength
  ) {
    validationError.value = null;
  }
  resizeTextarea();
}

function handleKeydown(event: KeyboardEvent): void {
  if (event.key !== "Enter" || event.shiftKey) {
    return;
  }
  if (isComposing.value || event.isComposing || event.keyCode === 229) {
    return;
  }
  event.preventDefault();
  void submit();
}

function openFilePicker(): void {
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

function handleDragOver(event: DragEvent): void {
  if (!props.handleLocalDrop) {
    return;
  }
  event.preventDefault();
  isDragActive.value = props.storageEnabled && !props.disabled;
}

function handleDragLeave(): void {
  if (!props.handleLocalDrop) {
    return;
  }
  isDragActive.value = false;
}

function handleDrop(event: DragEvent): void {
  if (!props.handleLocalDrop) {
    return;
  }
  event.preventDefault();
  event.stopPropagation();
  isDragActive.value = false;
  if (!props.storageEnabled || props.disabled) {
    return;
  }
  const dropped = event.dataTransfer?.files;
  if (dropped && dropped.length > 0) {
    addFiles(Array.from(dropped));
  }
}

function extractClipboardFiles(clipboard: DataTransfer | null): File[] {
  if (clipboard === null) {
    return [];
  }
  if (clipboard.files && clipboard.files.length > 0) {
    return Array.from(clipboard.files);
  }
  const extracted: File[] = [];
  if (clipboard.items) {
    for (const item of Array.from(clipboard.items)) {
      if (item.kind === "file") {
        const file = item.getAsFile();
        if (file !== null) {
          extracted.push(file);
        }
      }
    }
  }
  return extracted;
}

function handlePaste(event: ClipboardEvent): void {
  if (!props.storageEnabled || props.disabled) {
    return;
  }
  const pastedFiles = extractClipboardFiles(event.clipboardData);
  if (pastedFiles.length > 0) {
    event.preventDefault();
    addFiles(pastedFiles);
  }
}

async function submit(): Promise<void> {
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
    attachments.markSubmitting();
  }
  const submitKey = props.conversationKey;
  const result = await submitComposerDraft(
    draft.value,
    props.maxLength,
    props.disabled || props.loading,
    (content) =>
      fileIds.length > 0 ? props.onSend(content, fileIds) : props.onSend(content),
    fileIds.length > 0,
  );
  const stillSameConversation = props.conversationKey === submitKey;
  if (stillSameConversation) {
    validationError.value = result.error;
  }
  if (result.clearDraft) {
    draftByConversation.delete(submitKey);
    attachments.clearSubmitted();
    if (stillSameConversation) {
      draft.value = "";
      await nextTick();
      resizeTextarea();
    }
  } else if (fileIds.length > 0) {
    if (stillSameConversation) {
      attachments.revertSubmitting();
    } else {
      attachments.clearSubmitted();
    }
  }
}

function focus(): void {
  textareaRef.value?.focus();
}

function setDraft(
  text: string,
  options: Readonly<{ focus?: boolean }> = {},
): void {
  draft.value = text;
  draftByConversation.set(props.conversationKey, text);
  validationError.value = null;
  void nextTick(() => {
    resizeTextarea();
    if (options.focus === true) {
      const el = textareaRef.value;
      if (el !== null) {
        el.focus();
        el.setSelectionRange(text.length, text.length);
      }
    }
  });
}

watch(
  () => props.conversationKey,
  (nextKey, prevKey) => {
    if (prevKey !== undefined && prevKey !== nextKey) {
      if (draft.value.length > 0) {
        draftByConversation.set(prevKey, draft.value);
      } else {
        draftByConversation.delete(prevKey);
      }
      draft.value = draftByConversation.get(nextKey) ?? "";
      validationError.value = null;
      void nextTick(() => resizeTextarea());
    }
  },
);

watch(
  () => props.disabled,
  (disabled) => {
    if (!disabled) {
      validationError.value = null;
    }
  },
);

defineExpose({
  focus,
  setDraft,
  openFilePicker,
  hasPendingAttachments,
  hasActiveUploads,
  removeUploadedFile,
  cancelPendingUploads,
  addFiles,
});
</script>

<template>
  <div
    ref="composer"
    class="chat-composer"
    :class="{ 'chat-composer--drag-active': isDragActive }"
    data-testid="composer"
    @dragover="handleDragOver"
    @dragleave.self="handleDragLeave"
    @drop="handleDrop"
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

    <div class="chat-composer__shell">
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
          :class="[
            `upload-chip--${chip.status}`,
            chip.previewUrl !== null ? 'upload-chip--image' : 'upload-chip--file',
          ]"
          :title="
            chip.status === 'failed' && chip.error
              ? `${chip.filename}：${chip.error}`
              : chip.filename
          "
          data-testid="upload-chip"
        >
          <!-- Image Thumbnail Chip -->
          <template v-if="chip.previewUrl !== null">
            <component
              :is="chip.status === 'ready' && chip.summary !== null ? 'button' : 'div'"
              :type="chip.status === 'ready' && chip.summary !== null ? 'button' : undefined"
              class="upload-chip__image-trigger"
              :aria-label="`预览图片 ${chip.filename}`"
              @click="
                chip.status === 'ready' && chip.summary !== null
                  ? emit('previewFile', chip.summary)
                  : undefined
              "
            >
              <img
                :src="chip.previewUrl"
                :alt="chip.filename"
                class="upload-chip__thumb"
              />
              <span class="visually-hidden">{{ chip.filename }}</span>
              <span
                v-if="chip.status !== 'ready'"
                class="upload-chip__image-overlay"
                :class="{ 'upload-chip__image-overlay--failed': chip.status === 'failed' }"
              >
                <Loader2
                  v-if="
                    chip.status === 'uploading' ||
                    chip.status === 'finalizing' ||
                    chip.status === 'submitting'
                  "
                  class="upload-chip__spinner"
                  :size="15"
                  :stroke-width="2.2"
                  aria-hidden="true"
                />
                <AlertCircle
                  v-else
                  :size="16"
                  :stroke-width="2.2"
                  aria-hidden="true"
                />
                <span
                  v-if="chip.status === 'uploading'"
                  class="upload-chip__overlay-text"
                  data-testid="upload-chip-progress"
                >
                  {{ chip.progress }}%
                </span>
                <span
                  v-else-if="chip.status === 'finalizing'"
                  class="upload-chip__overlay-text"
                  data-testid="upload-chip-finalizing"
                >
                  校验中
                </span>
              </span>
            </component>
            <button
              v-if="chip.status === 'failed'"
              type="button"
              class="upload-chip__corner-btn upload-chip__corner-btn--retry"
              aria-label="重试上传"
              title="重试上传"
              @click="retryChip(chip.localId)"
            >
              <RotateCw :size="11" :stroke-width="2.2" aria-hidden="true" />
            </button>
            <button
              v-if="chip.status !== 'submitting'"
              type="button"
              class="upload-chip__corner-btn"
              :aria-label="
                chip.status === 'uploading' || chip.status === 'finalizing'
                  ? '取消上传'
                  : '移除附件'
              "
              :title="
                chip.status === 'uploading' || chip.status === 'finalizing'
                  ? '取消上传'
                  : '移除附件'
              "
              data-testid="upload-chip-remove"
              @click="removeChip(chip.localId)"
            >
              <X :size="11" :stroke-width="2.2" aria-hidden="true" />
            </button>
          </template>

          <!-- Document / Table / Video File Chip -->
          <template v-else>
            <component
              :is="chip.status === 'ready' && chip.summary !== null ? 'button' : 'div'"
              :type="chip.status === 'ready' && chip.summary !== null ? 'button' : undefined"
              class="upload-chip__main"
              :class="{
                'upload-chip__main--interactive':
                  chip.status === 'ready' && chip.summary !== null,
              }"
              :title="
                chip.status === 'ready' ? `预览 ${chip.filename}` : chip.filename
              "
              @click="
                chip.status === 'ready' && chip.summary !== null
                  ? emit('previewFile', chip.summary)
                  : undefined
              "
            >
              <span
                class="upload-chip__icon"
                :class="`upload-chip__icon--${chipCategory(chip)}`"
                aria-hidden="true"
              >
                <Loader2
                  v-if="
                    chip.status === 'uploading' ||
                    chip.status === 'finalizing' ||
                    chip.status === 'submitting'
                  "
                  class="upload-chip__spinner"
                  :size="15"
                  :stroke-width="2"
                />
                <AlertCircle
                  v-else-if="chip.status === 'failed'"
                  class="upload-chip__error-icon"
                  :size="15"
                  :stroke-width="2"
                />
                <component
                  :is="chipIconComponent(chip)"
                  v-else
                  :size="15"
                  :stroke-width="1.8"
                />
              </span>

              <span class="upload-chip__body">
                <span class="upload-chip__name">{{ chip.filename }}</span>
                <span
                  v-if="chip.status === 'ready'"
                  class="upload-chip__meta"
                >
                  {{ chipExtension(chip) }} · {{ formatBytes(chip.sizeBytes) }}
                </span>
                <span
                  v-else-if="chip.status === 'uploading'"
                  class="upload-chip__meta upload-chip__percent"
                  data-testid="upload-chip-progress"
                >
                  {{ formatBytes(chip.sizeBytes) }} · {{ chip.progress }}%
                </span>
                <span
                  v-else-if="chip.status === 'finalizing'"
                  class="upload-chip__meta upload-chip__percent"
                  data-testid="upload-chip-finalizing"
                >
                  校验中…
                </span>
                <span
                  v-else-if="chip.status === 'submitting'"
                  class="upload-chip__meta upload-chip__percent"
                >
                  发送中…
                </span>
                <span
                  v-else-if="chip.status === 'failed'"
                  class="upload-chip__meta upload-chip__error-text"
                  role="alert"
                >
                  上传失败
                </span>
              </span>
            </component>

            <div class="upload-chip__actions">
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
                v-if="chip.status !== 'submitting'"
                type="button"
                class="upload-chip__btn"
                :aria-label="
                  chip.status === 'uploading' || chip.status === 'finalizing'
                    ? '取消上传'
                    : '移除附件'
                "
                :title="
                  chip.status === 'uploading' || chip.status === 'finalizing'
                    ? '取消上传'
                    : '移除附件'
                "
                data-testid="upload-chip-remove"
                @click="removeChip(chip.localId)"
              >
                <X :size="12" :stroke-width="2" aria-hidden="true" />
              </button>
            </div>
            <div
              v-if="chip.status === 'uploading' || chip.status === 'finalizing'"
              class="upload-chip__progress-track"
              aria-hidden="true"
            >
              <div
                class="upload-chip__progress-fill"
                :style="{ width: `${chip.progress}%` }"
              ></div>
            </div>
          </template>
        </div>
      </div>

      <div class="chat-composer__editor-wrap">
        <textarea
          ref="textareaRef"
          v-model="draft"
          class="chat-composer__textarea"
          rows="1"
          :disabled="props.disabled"
          :maxlength="props.maxLength"
          :placeholder="props.placeholder"
          :aria-label="props.placeholder"
          aria-multiline="true"
          data-testid="composer-input"
          @input="handleInput"
          @keydown="handleKeydown"
          @paste="handlePaste"
          @compositionstart="isComposing = true"
          @compositionend="isComposing = false"
        ></textarea>

        <div class="chat-composer__bar">
          <div class="chat-composer__bar-left">
            <button
              v-if="props.storageEnabled"
              type="button"
              class="icon-button chat-composer__attach"
              :disabled="props.disabled"
              aria-label="上传附件"
              :title="`添加附件（支持拖拽或粘贴，单文件上限 ${formatBytes(props.maxUploadBytes)}）`"
              data-testid="composer-attach"
              @click="openFilePicker"
            >
              <Plus :size="18" :stroke-width="1.9" aria-hidden="true" />
            </button>
            <p v-if="validationError" class="chat-composer__error" role="alert">
              {{ validationError }}
            </p>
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
              title="发送消息 (Enter)"
              data-testid="composer-send"
              @click="submit"
            >
              <Loader2
                v-if="props.loading"
                class="chat-composer__send-spinner"
                :size="16"
                :stroke-width="2.1"
                aria-hidden="true"
              />
              <ArrowUp
                v-else
                class="chat-composer__send-arrow"
                :size="16"
                :stroke-width="2.2"
                aria-hidden="true"
              />
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
