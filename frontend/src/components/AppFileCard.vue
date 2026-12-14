<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  AlertCircle,
  Download,
  File as FileIcon,
  FileAudio,
  FileCode2,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileVideo,
  Loader2,
  Trash2,
} from "@lucide/vue";

import { buildFileContentUrl } from "@/api";
import type { FileSummary } from "@/types";
import { formatBytes } from "@/utils/format";

const props = withDefaults(
  defineProps<{
    state?: "saving" | "ready" | "failed";
    file?: FileSummary | null;
    filename?: string | null;
    errorMessage?: string | null;
    compact?: boolean;
    variant?: "card" | "row";
    showDelete?: boolean;
    active?: boolean;
  }>(),
  {
    state: "ready",
    file: null,
    filename: null,
    errorMessage: null,
    compact: false,
    variant: "card",
    showDelete: false,
    active: false,
  },
);

const emit = defineEmits<{
  preview: [file: FileSummary];
  download: [file: FileSummary];
  delete: [file: FileSummary];
}>();

const thumbFailed = ref(false);

watch(
  () => props.file?.id,
  () => {
    thumbFailed.value = false;
  },
);

const displayName = computed(
  () => props.file?.filename ?? props.filename ?? "文件",
);

const mimeType = computed(() => props.file?.mime_type ?? "");

const isImageThumb = computed(
  () =>
    props.state === "ready" &&
    props.file !== null &&
    !thumbFailed.value &&
    mimeType.value.toLowerCase().startsWith("image/"),
);

const inlineUrl = computed(() =>
  props.file !== null ? buildFileContentUrl(props.file.id, "inline") : null,
);

type FileVisualCategory =
  | "spreadsheet"
  | "code"
  | "media"
  | "document"
  | "generic";

const fileCategory = computed<FileVisualCategory>(() => {
  const mime = mimeType.value.toLowerCase();
  const lowerName = displayName.value.toLowerCase();
  if (
    mime === "text/csv" ||
    mime === "text/tab-separated-values" ||
    mime.includes("spreadsheet") ||
    lowerName.endsWith(".csv") ||
    lowerName.endsWith(".tsv") ||
    lowerName.endsWith(".xlsx")
  ) {
    return "spreadsheet";
  }
  if (
    mime === "text/html" ||
    mime === "application/json" ||
    mime.includes("javascript") ||
    mime.includes("typescript") ||
    mime.includes("python") ||
    mime.includes("xml") ||
    lowerName.endsWith(".py") ||
    lowerName.endsWith(".ts") ||
    lowerName.endsWith(".js") ||
    lowerName.endsWith(".json") ||
    lowerName.endsWith(".html")
  ) {
    return "code";
  }
  if (
    mime.startsWith("image/") ||
    mime.startsWith("video/") ||
    mime.startsWith("audio/")
  ) {
    return "media";
  }
  if (
    mime === "application/pdf" ||
    mime === "text/markdown" ||
    mime.startsWith("text/") ||
    lowerName.endsWith(".md") ||
    lowerName.endsWith(".pdf")
  ) {
    return "document";
  }
  return "generic";
});

const iconComponent = computed(() => {
  const mime = mimeType.value.toLowerCase();
  if (mime.startsWith("image/")) {
    return FileImage;
  }
  if (mime.startsWith("video/")) {
    return FileVideo;
  }
  if (mime.startsWith("audio/")) {
    return FileAudio;
  }
  if (fileCategory.value === "spreadsheet") {
    return FileSpreadsheet;
  }
  if (fileCategory.value === "code") {
    return FileCode2;
  }
  if (fileCategory.value === "document") {
    return FileText;
  }
  return FileIcon;
});

const formattedSize = computed(() =>
  props.file !== null ? formatBytes(props.file.size_bytes) : null,
);

const kindLabel = computed(() => {
  if (props.file === null) {
    return null;
  }
  return props.file.kind === "artifact" ? "产物" : "上传";
});

const extensionBadge = computed(() => {
  const name = displayName.value;
  const dotIdx = name.lastIndexOf(".");
  if (dotIdx > 0 && dotIdx < name.length - 1) {
    return name.slice(dotIdx + 1).toUpperCase().slice(0, 8);
  }
  const slashIdx = mimeType.value.indexOf("/");
  if (slashIdx > 0) {
    return mimeType.value.slice(slashIdx + 1).toUpperCase().slice(0, 8);
  }
  return "FILE";
});

const downloadUrl = computed(() =>
  props.file !== null ? buildFileContentUrl(props.file.id, "attachment") : null,
);

const cardMetaText = computed(() => {
  const parts: string[] = [extensionBadge.value];
  if (formattedSize.value !== null) {
    parts.push(formattedSize.value);
  }
  return parts.join(" · ");
});

const rowTooltip = computed(() => {
  const parts: string[] = [displayName.value];
  if (kindLabel.value !== null) {
    parts.push(kindLabel.value);
  }
  if (formattedSize.value !== null) {
    parts.push(formattedSize.value);
  }
  return parts.join(" · ");
});

const isRow = computed(() => props.variant === "row");

const isInteractive = computed(
  () => props.state === "ready" && props.file !== null,
);

function handleTriggerClick(): void {
  if (props.state === "ready" && props.file !== null) {
    emit("preview", props.file);
  }
}

function handleDownloadClick(): void {
  if (props.file !== null) {
    emit("download", props.file);
  }
}

function handleDeleteClick(): void {
  if (props.file !== null) {
    emit("delete", props.file);
  }
}
</script>

<template>
  <div
    class="file-card"
    :class="{
      'file-card--saving': props.state === 'saving',
      'file-card--ready': props.state === 'ready',
      'file-card--failed': props.state === 'failed',
      'file-card--compact': props.compact,
      'file-card--row': isRow,
      'file-card--active': props.active,
    }"
    :data-file-id="props.file?.id"
    :data-file-state="props.state"
    data-testid="file-card"
  >
    <button
      v-if="isInteractive"
      type="button"
      class="file-card__trigger"
      :aria-label="`预览文件 ${displayName}`"
      :aria-current="props.active ? 'true' : undefined"
      :title="isRow ? rowTooltip : undefined"
      data-testid="file-card-trigger"
      @click="handleTriggerClick"
    >
      <span
        class="file-card__icon"
        :class="[
          `file-card__icon--${fileCategory}`,
          { 'file-card__icon--thumb': isImageThumb },
        ]"
        aria-hidden="true"
      >
        <img
          v-if="isImageThumb && inlineUrl !== null"
          :src="inlineUrl"
          alt=""
          class="file-card__thumb-img"
          loading="lazy"
          @error="thumbFailed = true"
        />
        <component
          :is="iconComponent"
          v-else
          :size="isRow ? 15 : 18"
          :stroke-width="1.75"
        />
      </span>

      <template v-if="isRow">
        <span class="file-card__name">{{ displayName }}</span>
        <span v-if="formattedSize !== null" class="file-card__row-size">
          {{ formattedSize }}
        </span>
      </template>

      <span v-else class="file-card__body">
        <span class="file-card__name" :title="displayName">{{ displayName }}</span>
        <span class="file-card__meta">{{ cardMetaText }}</span>
      </span>
    </button>

    <div
      v-else
      class="file-card__trigger file-card__trigger--static"
      role="status"
      :aria-label="
        props.state === 'saving'
          ? `正在保存文件 ${displayName}`
          : `文件 ${displayName} 保存失败`
      "
    >
      <span class="file-card__icon" aria-hidden="true">
        <Loader2
          v-if="props.state === 'saving'"
          class="file-card__spinner"
          :size="18"
          :stroke-width="2"
        />
        <AlertCircle v-else :size="18" :stroke-width="2" />
      </span>
      <span class="file-card__body">
        <span class="file-card__name" :title="displayName">{{ displayName }}</span>
        <span v-if="props.state === 'saving'" class="file-card__meta">
          正在保存文件…
        </span>
        <span v-else class="file-card__meta file-card__meta--error">
          {{ props.errorMessage ?? "文件保存失败" }}
        </span>
      </span>
    </div>

    <div v-if="isInteractive && props.file !== null" class="file-card__actions">
      <a
        v-if="downloadUrl !== null"
        class="icon-button file-card__action"
        :href="downloadUrl"
        :download="props.file.filename"
        :aria-label="`下载文件 ${props.file.filename}`"
        title="下载文件"
        @click="handleDownloadClick"
      >
        <Download :size="15" :stroke-width="1.8" aria-hidden="true" />
      </a>
      <button
        v-if="props.showDelete"
        type="button"
        class="icon-button file-card__action file-card__action--danger"
        :aria-label="`删除文件 ${props.file.filename}`"
        title="删除文件"
        @click="handleDeleteClick"
      >
        <Trash2 :size="15" :stroke-width="1.8" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>
