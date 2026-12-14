<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { Check, Copy, WrapText } from "@lucide/vue";

import { notifyError, notifyToast } from "@/errors";
import type { EntityId } from "@/types";

import { getPreviewUiState, patchPreviewUiState } from "./preview-cache";
import { isJsonFile } from "./resolve-preview";

const props = withDefaults(
  defineProps<{
    fileId?: EntityId | null;
    text: string;
    mimeType: string;
    filename: string;
    truncated?: boolean;
    downloadUrl: string;
  }>(),
  {
    fileId: null,
    truncated: false,
  },
);

const copied = ref(false);
const wrapLines = ref(true);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

watch(
  () => props.fileId,
  (id) => {
    if (id !== null) {
      wrapLines.value = getPreviewUiState(id).codeWrap ?? true;
    }
  },
  { immediate: true },
);

watch(wrapLines, (next) => {
  if (props.fileId !== null) {
    patchPreviewUiState(props.fileId, { codeWrap: next });
  }
});

const displayText = computed(() => {
  if (!isJsonFile(props.mimeType, props.filename) || props.truncated) {
    return props.text;
  }
  try {
    return JSON.stringify(JSON.parse(props.text), null, 2);
  } catch {
    return props.text;
  }
});

const lineCount = computed(() =>
  displayText.value.length === 0 ? 0 : displayText.value.split("\n").length,
);

async function copyText(): Promise<void> {
  if (typeof navigator === "undefined" || !navigator.clipboard) {
    notifyError(new Error("Clipboard unavailable"), "copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(displayText.value);
    copied.value = true;
    if (props.truncated) {
      notifyToast("已复制前 1 MB 已预览内容，完整文件请下载。", "info");
    }
    if (copyResetTimer !== null) {
      clearTimeout(copyResetTimer);
    }
    copyResetTimer = setTimeout(() => {
      copied.value = false;
      copyResetTimer = null;
    }, 1500);
  } catch (error: unknown) {
    notifyError(error, "copy");
  }
}

onBeforeUnmount(() => {
  if (copyResetTimer !== null) {
    clearTimeout(copyResetTimer);
    copyResetTimer = null;
  }
});
</script>

<template>
  <div class="preview-code" data-testid="preview-code">
    <div class="preview-toolbar">
      <div class="preview-toolbar__group">
        <button
          type="button"
          class="secondary-button preview-toolbar__btn"
          :class="{ 'preview-toolbar__btn--active': wrapLines }"
          :aria-pressed="wrapLines"
          @click="wrapLines = !wrapLines"
        >
          <WrapText :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>自动换行</span>
        </button>
        <button
          type="button"
          class="secondary-button preview-toolbar__btn"
          @click="copyText"
        >
          <Check v-if="copied" :size="14" :stroke-width="2" aria-hidden="true" />
          <Copy v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>
            {{ copied ? "已复制" : props.truncated ? "复制已预览部分" : "复制内容" }}
          </span>
        </button>
      </div>
      <span class="preview-code__stats">{{ lineCount }} 行</span>
    </div>

    <div v-if="props.truncated" class="preview-notice" role="status" data-testid="preview-truncated">
      <span>文件超过 1 MB，已截断展示前 1 MB 内容。</span>
      <a :href="props.downloadUrl" :download="props.filename">下载完整文件</a>
    </div>

    <pre
      class="preview-code__pre"
      :class="{ 'preview-code__pre--wrap': wrapLines }"
    ><code>{{ displayText }}</code></pre>
  </div>
</template>
