<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import {
  AlertCircle,
  ArrowLeft,
  Download,
  Loader2,
  Maximize2,
  Trash2,
  X,
} from "@lucide/vue";

import { buildFileContentUrl } from "@/api";
import type { FileSummary } from "@/types";

import BinaryFallbackCard from "./preview/BinaryFallbackCard.vue";
import CodeTextPreview from "./preview/CodeTextPreview.vue";
import HtmlSandboxPreview from "./preview/HtmlSandboxPreview.vue";
import ImagePreview from "./preview/ImagePreview.vue";
import MarkdownPreview from "./preview/MarkdownPreview.vue";
import MediaPreview from "./preview/MediaPreview.vue";
import PdfPreview from "./preview/PdfPreview.vue";
import { type PreviewKind, resolvePreviewKind } from "./preview/resolve-preview";
import TablePreview from "./preview/TablePreview.vue";

const MAX_TEXT_PREVIEW_BYTES = 1_048_576; // 1 MiB
const MAX_XLSX_PREVIEW_BYTES = 20 * 1024 * 1024; // 20 MiB

const props = withDefaults(
  defineProps<{
    file: FileSummary;
    inModal?: boolean;
    fetcher?: typeof fetch;
  }>(),
  {
    inModal: false,
    fetcher: undefined,
  },
);

const emit = defineEmits<{
  back: [];
  close: [];
  expand: [];
  delete: [file: FileSummary];
}>();

const kind = computed<PreviewKind>(() =>
  resolvePreviewKind(props.file.mime_type, props.file.filename),
);
const inlineUrl = computed(() => buildFileContentUrl(props.file.id, "inline"));
const downloadUrl = computed(() =>
  buildFileContentUrl(props.file.id, "attachment"),
);

const loading = ref(false);
const fetchError = ref<string | null>(null);
const textContent = ref<string>("");
const textTruncated = ref(false);
const binaryBuffer = ref<ArrayBuffer | null>(null);
const xlsxTooLarge = ref(false);

let activeController: AbortController | null = null;
let loadGeneration = 0;

function abortActiveFetch(): void {
  if (activeController !== null) {
    activeController.abort();
    activeController = null;
  }
}

function needsFetch(previewKind: PreviewKind): boolean {
  return (
    previewKind === "markdown" ||
    previewKind === "code" ||
    previewKind === "csv" ||
    previewKind === "html" ||
    previewKind === "xlsx"
  );
}

async function loadContent(file: FileSummary, previewKind: PreviewKind): Promise<void> {
  abortActiveFetch();
  const gen = ++loadGeneration;
  fetchError.value = null;
  textContent.value = "";
  textTruncated.value = false;
  binaryBuffer.value = null;
  xlsxTooLarge.value = false;

  if (!needsFetch(previewKind)) {
    loading.value = false;
    return;
  }

  if (previewKind === "xlsx" && file.size_bytes > MAX_XLSX_PREVIEW_BYTES) {
    xlsxTooLarge.value = true;
    loading.value = false;
    return;
  }

  const fetchImpl = props.fetcher ?? (typeof fetch === "function" ? fetch : null);
  if (fetchImpl === null) {
    loading.value = false;
    return;
  }

  const controller = new AbortController();
  activeController = controller;
  loading.value = true;

  try {
    const isTruncatedText =
      previewKind !== "xlsx" && file.size_bytes > MAX_TEXT_PREVIEW_BYTES;
    const headers: Record<string, string> = {};
    if (isTruncatedText) {
      headers.Range = `bytes=0-${MAX_TEXT_PREVIEW_BYTES - 1}`;
    }
    const response = await fetchImpl(buildFileContentUrl(file.id, "inline"), {
      method: "GET",
      credentials: "same-origin",
      headers,
      signal: controller.signal,
    });
    if (gen !== loadGeneration) {
      return;
    }
    if (!response.ok && response.status !== 206) {
      fetchError.value = "无法加载文件预览内容，请稍后重试或直接下载。";
      return;
    }
    if (previewKind === "xlsx") {
      const buffer = await response.arrayBuffer();
      if (gen !== loadGeneration) {
        return;
      }
      binaryBuffer.value = buffer;
    } else {
      const rawText = await response.text();
      if (gen !== loadGeneration) {
        return;
      }
      textContent.value = rawText;
      textTruncated.value = isTruncatedText;
    }
  } catch (error: unknown) {
    if (controller.signal.aborted || gen !== loadGeneration) {
      return;
    }
    if (error instanceof DOMException && error.name === "AbortError") {
      return;
    }
    fetchError.value = "加载文件预览失败，请检查网络或直接下载。";
  } finally {
    if (activeController === controller) {
      activeController = null;
    }
    if (gen === loadGeneration) {
      loading.value = false;
    }
  }
}

watch(
  () => [props.file.id, props.file.etag, kind.value] as const,
  () => {
    void loadContent(props.file, kind.value);
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  abortActiveFetch();
});
</script>

<template>
  <section
    class="file-preview"
    :class="{ 'file-preview--modal': props.inModal }"
    aria-label="文件预览"
    data-testid="file-preview"
  >
    <header class="file-preview__header">
      <div class="file-preview__title-group">
        <button
          v-if="!props.inModal"
          type="button"
          class="icon-button"
          aria-label="返回文件列表"
          title="返回文件列表"
          data-testid="file-preview-back"
          @click="emit('back')"
        >
          <ArrowLeft :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <h3 class="file-preview__filename" :title="props.file.filename">
          {{ props.file.filename }}
        </h3>
      </div>

      <div class="file-preview__actions">
        <button
          v-if="!props.inModal"
          type="button"
          class="icon-button"
          aria-label="全屏放大预览"
          title="放大预览"
          data-testid="file-preview-expand"
          @click="emit('expand')"
        >
          <Maximize2 :size="15" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <a
          class="icon-button"
          :href="downloadUrl"
          :download="props.file.filename"
          aria-label="下载文件"
          title="下载文件"
          data-testid="file-preview-download"
        >
          <Download :size="15" :stroke-width="1.8" aria-hidden="true" />
        </a>
        <button
          type="button"
          class="icon-button file-card__action--danger"
          aria-label="删除文件"
          title="删除文件"
          data-testid="file-preview-delete"
          @click="emit('delete', props.file)"
        >
          <Trash2 :size="15" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <button
          type="button"
          class="icon-button"
          :aria-label="props.inModal ? '关闭放大预览' : '关闭预览侧栏'"
          :title="props.inModal ? '关闭' : '关闭侧栏'"
          data-testid="file-preview-close"
          @click="emit('close')"
        >
          <X :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>
    </header>

    <div class="file-preview__body">
      <div v-if="loading" class="preview-loading" role="status" data-testid="file-preview-loading">
        <Loader2 class="file-card__spinner" :size="18" :stroke-width="2" aria-hidden="true" />
        <span>正在加载预览…</span>
      </div>

      <div v-else-if="fetchError !== null" class="preview-error" role="alert">
        <AlertCircle :size="18" :stroke-width="1.9" aria-hidden="true" />
        <p>{{ fetchError }}</p>
        <div class="preview-error__actions">
          <button
            type="button"
            class="secondary-button"
            @click="loadContent(props.file, kind)"
          >
            重试
          </button>
          <a
            class="primary-button"
            :href="downloadUrl"
            :download="props.file.filename"
          >
            直接下载
          </a>
        </div>
      </div>

      <ImagePreview
        v-else-if="kind === 'image'"
        :file="props.file"
        :inline-url="inlineUrl"
      />
      <MediaPreview
        v-else-if="kind === 'media'"
        :file="props.file"
        :inline-url="inlineUrl"
      />
      <PdfPreview
        v-else-if="kind === 'pdf'"
        :file="props.file"
        :inline-url="inlineUrl"
      />
      <MarkdownPreview
        v-else-if="kind === 'markdown'"
        :text="textContent"
        :truncated="textTruncated"
        :download-url="downloadUrl"
        :filename="props.file.filename"
      />
      <CodeTextPreview
        v-else-if="kind === 'code'"
        :text="textContent"
        :mime-type="props.file.mime_type"
        :filename="props.file.filename"
        :truncated="textTruncated"
        :download-url="downloadUrl"
      />
      <HtmlSandboxPreview
        v-else-if="kind === 'html'"
        :html-text="textContent"
        :filename="props.file.filename"
      />
      <TablePreview
        v-else-if="kind === 'csv'"
        :file="props.file"
        mode="csv"
        :text="textContent"
        :download-url="downloadUrl"
      />
      <BinaryFallbackCard
        v-else-if="kind === 'xlsx' && xlsxTooLarge"
        :file="props.file"
        :download-url="downloadUrl"
        notice="电子表格超过 20 MB 在线预览限制，请下载后在本地打开。"
      />
      <TablePreview
        v-else-if="kind === 'xlsx'"
        :file="props.file"
        mode="xlsx"
        :buffer="binaryBuffer"
        :download-url="downloadUrl"
      />
      <BinaryFallbackCard
        v-else
        :file="props.file"
        :download-url="downloadUrl"
      />
    </div>
  </section>
</template>
