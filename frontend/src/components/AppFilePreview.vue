<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import {
  AlertCircle,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Download,
  Link2,
  LocateFixed,
  Maximize2,
  MoreHorizontal,
  Trash2,
  X,
} from "@lucide/vue";

import {
  buildFileContentUrl,
  fetchFilePreviewBuffer,
  fetchFilePreviewText,
} from "@/api";
import {
  pushOverlayLayer,
  removeOverlayLayer,
} from "@/composables/useOverlayStack";
import { useCopyToClipboard } from "@/composables/useCopyToClipboard";
import { resolveUserError } from "@/errors";
import type { FileSummary } from "@/types";
import { formatBytes, formatRelativeTime } from "@/utils/format";

import BinaryFallbackCard from "./preview/BinaryFallbackCard.vue";
import CodeTextPreview from "./preview/CodeTextPreview.vue";
import HtmlSandboxPreview from "./preview/HtmlSandboxPreview.vue";
import ImagePreview from "./preview/ImagePreview.vue";
import MarkdownPreview from "./preview/MarkdownPreview.vue";
import MediaPreview from "./preview/MediaPreview.vue";
import PdfPreview from "./preview/PdfPreview.vue";
import {
  getCachedPreviewPayload,
  setCachedPreviewPayload,
} from "./preview/preview-cache";
import {
  type PreviewKind,
  getFileExtensionLabel,
  resolvePreviewKind,
} from "./preview/resolve-preview";
import TablePreview from "./preview/TablePreview.vue";

const MAX_TEXT_PREVIEW_BYTES = 1_048_576; // 1 MiB
const MAX_XLSX_PREVIEW_BYTES = 20 * 1024 * 1024; // 20 MiB

const props = withDefaults(
  defineProps<{
    file: FileSummary;
    files?: readonly FileSummary[];
    inModal?: boolean;
    active?: boolean;
    showBack?: boolean;
  }>(),
  {
    files: () => [],
    inModal: false,
    active: true,
    showBack: true,
  },
);

const emit = defineEmits<{
  back: [];
  close: [];
  expand: [];
  delete: [file: FileSummary];
  stepFile: [file: FileSummary];
  locate: [file: FileSummary];
}>();

const isClient = typeof document !== "undefined";
const kind = computed<PreviewKind>(() =>
  resolvePreviewKind(props.file.mime_type, props.file.filename),
);
const inlineUrl = computed(() => buildFileContentUrl(props.file.id, "inline"));
const downloadUrl = computed(() =>
  buildFileContentUrl(props.file.id, "attachment"),
);

const currentIndex = computed(() =>
  props.files.findIndex((item) => item.id === props.file.id),
);
const showPager = computed(
  () => props.files.length > 1 && currentIndex.value >= 0,
);

const kindLabel = computed(() =>
  props.file.kind === "artifact" ? "产物" : "上传",
);

const extensionLabel = computed(() =>
  getFileExtensionLabel(props.file.filename),
);

const metaSubtitle = computed(() => {
  const parts = [
    kindLabel.value,
    extensionLabel.value,
    formatBytes(props.file.size_bytes),
  ];
  const relative = formatRelativeTime(props.file.created_at);
  if (relative.length > 0) {
    parts.push(relative);
  }
  return parts.join(" · ");
});

const loading = ref(false);
const fetchError = ref<string | null>(null);
const textContent = ref<string>("");
const textTruncated = ref(false);
const binaryBuffer = ref<ArrayBuffer | null>(null);
const xlsxTooLarge = ref(false);

const moreMenuOpen = ref(false);
const moreMenuStyle = ref<Record<string, string>>({});
const moreTriggerRef = ref<HTMLButtonElement | null>(null);
const moreMenuRef = ref<HTMLDivElement | null>(null);
const moreMenuOverlayId = Symbol("mera-file-preview-more-menu");
const { copy } = useCopyToClipboard();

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

async function loadContent(
  file: FileSummary,
  previewKind: PreviewKind,
  forceRefresh = false,
): Promise<void> {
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

  if (!forceRefresh) {
    const cached = getCachedPreviewPayload(file.id, file.etag, previewKind);
    if (cached !== null) {
      if (cached.kind === "buffer") {
        binaryBuffer.value = cached.buffer;
      } else {
        textContent.value = cached.text;
        textTruncated.value = cached.truncated;
      }
      loading.value = false;
      return;
    }
  }

  const controller = new AbortController();
  activeController = controller;
  loading.value = true;

  try {
    if (previewKind === "xlsx") {
      const buffer = await fetchFilePreviewBuffer(file.id, {
        signal: controller.signal,
      });
      if (gen !== loadGeneration) {
        return;
      }
      binaryBuffer.value = buffer;
      setCachedPreviewPayload(file.id, file.etag, previewKind, {
        kind: "buffer",
        buffer,
      });
    } else {
      const result = await fetchFilePreviewText(file.id, {
        maxBytes: MAX_TEXT_PREVIEW_BYTES,
        fileSizeBytes: file.size_bytes,
        signal: controller.signal,
      });
      if (gen !== loadGeneration) {
        return;
      }
      textContent.value = result.text;
      textTruncated.value = result.truncated;
      setCachedPreviewPayload(file.id, file.etag, previewKind, {
        kind: "text",
        text: result.text,
        truncated: result.truncated,
      });
    }
  } catch (error: unknown) {
    if (controller.signal.aborted || gen !== loadGeneration) {
      return;
    }
    if (error instanceof DOMException && error.name === "AbortError") {
      return;
    }
    fetchError.value = resolveUserError(error, "file_preview").message;
  } finally {
    if (activeController === controller) {
      activeController = null;
    }
    if (gen === loadGeneration) {
      loading.value = false;
    }
  }
}

function stepSibling(delta: -1 | 1): void {
  if (!showPager.value) {
    return;
  }
  const total = props.files.length;
  const nextIndex = (currentIndex.value + delta + total) % total;
  const target = props.files[nextIndex];
  if (target !== undefined) {
    emit("stepFile", target);
  }
}

function closeMoreMenu(restoreFocus = false): void {
  if (!moreMenuOpen.value) {
    return;
  }
  moreMenuOpen.value = false;
  if (restoreFocus) {
    moreTriggerRef.value?.focus();
  }
}

function toggleMoreMenu(): void {
  if (moreMenuOpen.value) {
    closeMoreMenu(true);
    return;
  }
  const rect = moreTriggerRef.value?.getBoundingClientRect();
  if (rect !== undefined) {
    moreMenuStyle.value = {
      top: `${Math.round(rect.bottom + 6)}px`,
      left: `${Math.max(12, Math.round(rect.right - 180))}px`,
    };
  }
  moreMenuOpen.value = true;
}

function handleDocumentPointerDown(event: PointerEvent): void {
  if (!moreMenuOpen.value) {
    return;
  }
  const target = event.target;
  if (!(target instanceof Node)) {
    return;
  }
  if (
    moreMenuRef.value?.contains(target) ||
    moreTriggerRef.value?.contains(target)
  ) {
    return;
  }
  closeMoreMenu();
}

async function copyFileLink(): Promise<void> {
  closeMoreMenu();
  const link =
    props.file.url ||
    (typeof window !== "undefined"
      ? `${window.location.origin}${inlineUrl.value}`
      : inlineUrl.value);
  await copy(link, "已复制文件链接");
}

function handleLocate(): void {
  closeMoreMenu();
  emit("locate", props.file);
}

function handleDeleteFromMenu(): void {
  closeMoreMenu();
  emit("delete", props.file);
}

watch(
  moreMenuOpen,
  async (isOpen) => {
    if (typeof document === "undefined") {
      return;
    }
    if (isOpen) {
      document.addEventListener("pointerdown", handleDocumentPointerDown, true);
      pushOverlayLayer({
        id: moreMenuOverlayId,
        modal: false,
        lockScroll: false,
        onEscape: () => closeMoreMenu(true),
      });
      await nextTick();
      const firstItem = moreMenuRef.value?.querySelector<HTMLButtonElement>(
        '[role="menuitem"]',
      );
      firstItem?.focus();
    } else {
      document.removeEventListener(
        "pointerdown",
        handleDocumentPointerDown,
        true,
      );
      removeOverlayLayer(moreMenuOverlayId);
    }
  },
);

watch(
  () => [props.file.id, props.file.etag, kind.value] as const,
  () => {
    closeMoreMenu();
    void loadContent(props.file, kind.value);
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  abortActiveFetch();
  if (typeof document !== "undefined") {
    document.removeEventListener("pointerdown", handleDocumentPointerDown, true);
    removeOverlayLayer(moreMenuOverlayId);
  }
});

const expandButtonRef = ref<HTMLButtonElement | null>(null);
const closeButtonRef = ref<HTMLButtonElement | null>(null);

function focusReturnTarget(): void {
  (expandButtonRef.value ?? closeButtonRef.value)?.focus();
}

defineExpose({
  focusReturnTarget,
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
          v-if="!props.inModal && props.showBack"
          type="button"
          class="icon-button"
          aria-label="返回上一视图"
          title="返回"
          data-testid="file-preview-back"
          @click="emit('back')"
        >
          <ArrowLeft :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>

        <div
          v-if="showPager"
          class="file-preview__pager"
          aria-label="切换文件"
        >
          <button
            type="button"
            class="icon-button file-preview__pager-btn"
            aria-label="上一份文件"
            title="上一份文件"
            data-testid="file-preview-prev"
            @click="stepSibling(-1)"
          >
            <ChevronLeft :size="14" :stroke-width="1.9" aria-hidden="true" />
          </button>
          <span class="file-preview__pager-num">
            {{ currentIndex + 1 }}/{{ props.files.length }}
          </span>
          <button
            type="button"
            class="icon-button file-preview__pager-btn"
            aria-label="下一份文件"
            title="下一份文件"
            data-testid="file-preview-next"
            @click="stepSibling(1)"
          >
            <ChevronRight :size="14" :stroke-width="1.9" aria-hidden="true" />
          </button>
        </div>

        <div class="file-preview__heading">
          <h3 class="file-preview__filename" :title="props.file.filename">
            {{ props.file.filename }}
          </h3>
          <span class="file-preview__meta" :title="metaSubtitle">
            {{ metaSubtitle }}
          </span>
        </div>
      </div>

      <div class="file-preview__actions">
        <button
          v-if="!props.inModal"
          ref="expandButtonRef"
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
          ref="moreTriggerRef"
          type="button"
          class="icon-button"
          aria-label="更多操作"
          title="更多操作"
          aria-haspopup="menu"
          :aria-expanded="moreMenuOpen"
          data-testid="file-preview-more"
          @click="toggleMoreMenu"
        >
          <MoreHorizontal :size="15" :stroke-width="1.9" aria-hidden="true" />
        </button>
        <button
          ref="closeButtonRef"
          type="button"
          class="icon-button"
          :aria-label="props.inModal ? '关闭放大预览' : '关闭右侧工作台'"
          :title="props.inModal ? '关闭 (Esc)' : '关闭右侧工作台'"
          data-testid="file-preview-close"
          @click="emit('close')"
        >
          <X :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>
    </header>

    <Teleport to="body" :disabled="!isClient">
      <div
        v-if="moreMenuOpen"
        ref="moreMenuRef"
        class="file-preview-more-menu"
        :style="moreMenuStyle"
        role="menu"
        data-testid="file-preview-more-menu"
      >
        <button
          type="button"
          class="file-preview-more-menu__item"
          role="menuitem"
          @click="handleLocate"
        >
          <LocateFixed :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>定位到对应对话</span>
        </button>
        <button
          type="button"
          class="file-preview-more-menu__item"
          role="menuitem"
          @click="copyFileLink"
        >
          <Link2 :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>复制文件链接</span>
        </button>
        <div class="file-preview-more-menu__sep" role="separator"></div>
        <button
          type="button"
          class="file-preview-more-menu__item file-preview-more-menu__item--danger"
          role="menuitem"
          data-testid="file-preview-delete"
          @click="handleDeleteFromMenu"
        >
          <Trash2 :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>删除文件…</span>
        </button>
      </div>
    </Teleport>

    <div class="file-preview__body">
      <div
        v-if="loading"
        class="preview-skeleton"
        role="status"
        aria-label="正在加载预览"
        data-testid="file-preview-loading"
      >
        <span class="visually-hidden">正在加载预览…</span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 38%"></span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 92%"></span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 84%"></span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 76%"></span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 58%"></span>
      </div>

      <div v-else-if="fetchError !== null" class="preview-error" role="alert">
        <AlertCircle :size="18" :stroke-width="1.9" aria-hidden="true" />
        <p>{{ fetchError }}</p>
        <div class="preview-error__actions">
          <button
            type="button"
            class="secondary-button"
            @click="loadContent(props.file, kind, true)"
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
        :download-url="downloadUrl"
      />
      <MediaPreview
        v-else-if="kind === 'media'"
        :file="props.file"
        :inline-url="inlineUrl"
        :download-url="downloadUrl"
        :active="props.active"
      />
      <PdfPreview
        v-else-if="kind === 'pdf'"
        :file="props.file"
        :inline-url="inlineUrl"
        :download-url="downloadUrl"
      />
      <MarkdownPreview
        v-else-if="kind === 'markdown'"
        :file-id="props.file.id"
        :text="textContent"
        :truncated="textTruncated"
        :download-url="downloadUrl"
        :filename="props.file.filename"
      />
      <CodeTextPreview
        v-else-if="kind === 'code'"
        :file-id="props.file.id"
        :text="textContent"
        :mime-type="props.file.mime_type"
        :filename="props.file.filename"
        :truncated="textTruncated"
        :download-url="downloadUrl"
      />
      <HtmlSandboxPreview
        v-else-if="kind === 'html'"
        :file-id="props.file.id"
        :html-text="textContent"
        :filename="props.file.filename"
        :truncated="textTruncated"
        :download-url="downloadUrl"
      />
      <TablePreview
        v-else-if="kind === 'csv'"
        :file="props.file"
        mode="csv"
        :text="textContent"
        :truncated-bytes="textTruncated"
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
