<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { Check, Code2, Copy, Eye, WrapText } from "@lucide/vue";

import AppMarkdown from "@/components/AppMarkdown.vue";
import { notifyError, notifyToast } from "@/errors";
import type { EntityId } from "@/types";

import { getPreviewUiState, patchPreviewUiState } from "./preview-cache";

const props = withDefaults(
  defineProps<{
    fileId?: EntityId | null;
    text: string;
    truncated?: boolean;
    downloadUrl: string;
    filename: string;
  }>(),
  {
    fileId: null,
    truncated: false,
  },
);

const showSource = ref(false);
const wrapLines = ref(true);
const copied = ref(false);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

watch(
  () => props.fileId,
  (id) => {
    if (id !== null) {
      const saved = getPreviewUiState(id);
      showSource.value = saved.mdShowSource ?? false;
      wrapLines.value = saved.codeWrap ?? true;
    }
  },
  { immediate: true },
);

watch([showSource, wrapLines], ([nextSource, nextWrap]) => {
  if (props.fileId !== null) {
    patchPreviewUiState(props.fileId, {
      mdShowSource: nextSource,
      codeWrap: nextWrap,
    });
  }
});

async function copyText(): Promise<void> {
  if (typeof navigator === "undefined" || !navigator.clipboard) {
    notifyError(new Error("Clipboard unavailable"), "copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(props.text);
    copied.value = true;
    if (props.truncated) {
      notifyToast("已复制前 1 MB 已预览文档，完整文件请下载。", "info");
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
  <div class="preview-markdown" data-testid="preview-markdown">
    <div class="preview-toolbar">
      <div class="preview-toolbar__group">
        <button
          type="button"
          class="secondary-button preview-toolbar__btn"
          :aria-pressed="showSource"
          data-testid="preview-toggle-source"
          @click="showSource = !showSource"
        >
          <Eye v-if="showSource" :size="14" :stroke-width="1.8" aria-hidden="true" />
          <Code2 v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>{{ showSource ? "渲染视图" : "源码视图" }}</span>
        </button>
        <button
          v-if="showSource"
          type="button"
          class="secondary-button preview-toolbar__btn"
          :class="{ 'preview-toolbar__btn--active': wrapLines }"
          :aria-pressed="wrapLines"
          @click="wrapLines = !wrapLines"
        >
          <WrapText :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>自动换行</span>
        </button>
      </div>
      <button
        type="button"
        class="secondary-button preview-toolbar__btn"
        @click="copyText"
      >
        <Check v-if="copied" :size="14" :stroke-width="2" aria-hidden="true" />
        <Copy v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>
          {{ copied ? "已复制" : props.truncated ? "复制已预览部分" : "复制" }}
        </span>
      </button>
    </div>

    <div v-if="props.truncated" class="preview-notice" role="status">
      <span>文档超过 1 MB，仅预览前 1 MB 内容。</span>
      <a :href="props.downloadUrl" :download="props.filename">下载完整文件</a>
    </div>

    <pre
      v-if="showSource"
      class="preview-code__pre"
      :class="{ 'preview-code__pre--wrap': wrapLines }"
    ><code>{{ props.text }}</code></pre>
    <div v-else class="preview-markdown__rendered">
      <AppMarkdown :content="props.text" />
    </div>
  </div>
</template>
