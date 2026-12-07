<script setup lang="ts">
import { computed } from "vue";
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

const props = withDefaults(
  defineProps<{
    state?: "saving" | "ready" | "failed";
    file?: FileSummary | null;
    filename?: string | null;
    errorMessage?: string | null;
    compact?: boolean;
    showDelete?: boolean;
    active?: boolean;
  }>(),
  {
    state: "ready",
    file: null,
    filename: null,
    errorMessage: null,
    compact: false,
    showDelete: false,
    active: false,
  },
);

const emit = defineEmits<{
  preview: [file: FileSummary];
  download: [file: FileSummary];
  delete: [file: FileSummary];
}>();

const displayName = computed(
  () => props.file?.filename ?? props.filename ?? "文件",
);

const mimeType = computed(() => props.file?.mime_type ?? "");

const iconComponent = computed(() => {
  const mime = mimeType.value.toLowerCase();
  const lowerName = displayName.value.toLowerCase();
  if (mime.startsWith("image/")) {
    return FileImage;
  }
  if (mime.startsWith("video/")) {
    return FileVideo;
  }
  if (mime.startsWith("audio/")) {
    return FileAudio;
  }
  if (
    mime === "text/csv" ||
    mime === "text/tab-separated-values" ||
    mime.includes("spreadsheet") ||
    lowerName.endsWith(".csv") ||
    lowerName.endsWith(".tsv") ||
    lowerName.endsWith(".xlsx")
  ) {
    return FileSpreadsheet;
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
    return FileCode2;
  }
  if (
    mime === "application/pdf" ||
    mime === "text/markdown" ||
    mime.startsWith("text/")
  ) {
    return FileText;
  }
  return FileIcon;
});

const formattedSize = computed(() => {
  if (props.file === null) {
    return null;
  }
  return formatFileSize(props.file.size_bytes);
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

const isInteractive = computed(
  () => props.state === "ready" && props.file !== null,
);

function handleCardClick(): void {
  if (props.state === "ready" && props.file !== null) {
    emit("preview", props.file);
  }
}

function handleDownloadClick(event: MouseEvent): void {
  event.stopPropagation();
  if (props.file !== null) {
    emit("download", props.file);
  }
}

function handleDeleteClick(event: MouseEvent): void {
  event.stopPropagation();
  if (props.file !== null) {
    emit("delete", props.file);
  }
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  if (bytes < 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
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
      'file-card--active': props.active,
    }"
    :role="isInteractive ? 'button' : 'status'"
    :tabindex="isInteractive ? 0 : undefined"
    :aria-label="
      props.state === 'saving'
        ? `正在保存文件 ${displayName}`
        : props.state === 'failed'
          ? `文件 ${displayName} 保存失败`
          : `预览文件 ${displayName}`
    "
    :data-file-id="props.file?.id"
    :data-file-state="props.state"
    data-testid="file-card"
    @click="handleCardClick"
    @keydown.enter.prevent="handleCardClick"
    @keydown.space.prevent="handleCardClick"
  >
    <span class="file-card__icon" aria-hidden="true">
      <Loader2
        v-if="props.state === 'saving'"
        class="file-card__spinner"
        :size="18"
        :stroke-width="2"
      />
      <AlertCircle
        v-else-if="props.state === 'failed'"
        :size="18"
        :stroke-width="2"
      />
      <component :is="iconComponent" v-else :size="18" :stroke-width="1.75" />
    </span>

    <div class="file-card__body">
      <span class="file-card__name" :title="displayName">{{ displayName }}</span>
      <span v-if="props.state === 'saving'" class="file-card__meta">
        正在保存文件…
      </span>
      <span v-else-if="props.state === 'failed'" class="file-card__meta file-card__meta--error">
        {{ props.errorMessage ?? "文件保存失败" }}
      </span>
      <span v-else class="file-card__meta">
        <span class="file-card__badge">{{ extensionBadge }}</span>
        <span v-if="formattedSize !== null">{{ formattedSize }}</span>
      </span>
    </div>

    <div v-if="props.state === 'ready' && props.file !== null" class="file-card__actions">
      <a
        v-if="downloadUrl !== null"
        class="icon-button file-card__action"
        :href="downloadUrl"
        :download="props.file.filename"
        aria-label="下载文件"
        title="下载文件"
        @click="handleDownloadClick"
      >
        <Download :size="15" :stroke-width="1.8" aria-hidden="true" />
      </a>
      <button
        v-if="props.showDelete"
        type="button"
        class="icon-button file-card__action file-card__action--danger"
        aria-label="删除文件"
        title="删除文件"
        @click="handleDeleteClick"
      >
        <Trash2 :size="15" :stroke-width="1.8" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>
