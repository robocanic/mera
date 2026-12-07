<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { Check, Code2, Copy, Eye } from "@lucide/vue";

import { notifyError } from "@/errors";

const props = withDefaults(
  defineProps<{
    htmlText: string;
    filename: string;
    truncated?: boolean;
    downloadUrl?: string;
  }>(),
  {
    truncated: false,
    downloadUrl: "",
  },
);

const showSource = ref(false);
const copied = ref(false);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

async function copySource(): Promise<void> {
  if (typeof navigator === "undefined" || !navigator.clipboard) {
    notifyError(new Error("Clipboard unavailable"), "copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(props.htmlText);
    copied.value = true;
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
  <div class="preview-html" data-testid="preview-html">
    <div class="preview-toolbar">
      <button
        type="button"
        class="secondary-button preview-toolbar__btn"
        :aria-pressed="showSource"
        data-testid="preview-html-toggle-source"
        @click="showSource = !showSource"
      >
        <Eye v-if="showSource" :size="14" :stroke-width="1.8" aria-hidden="true" />
        <Code2 v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>{{ showSource ? "沙箱预览" : "HTML 源码" }}</span>
      </button>
      <button
        type="button"
        class="secondary-button preview-toolbar__btn"
        @click="copySource"
      >
        <Check v-if="copied" :size="14" :stroke-width="2" aria-hidden="true" />
        <Copy v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>{{ copied ? "已复制" : "复制源码" }}</span>
      </button>
    </div>

    <div v-if="props.truncated" class="preview-notice" role="status">
      <span>HTML 文件超过 1 MB，已截断展示前 1 MB 内容。</span>
      <a
        v-if="props.downloadUrl"
        :href="props.downloadUrl"
        :download="props.filename"
      >
        下载完整文件
      </a>
    </div>

    <pre v-if="showSource" class="preview-code__pre"><code>{{ props.htmlText }}</code></pre>
    <iframe
      v-else
      class="preview-html__frame"
      sandbox="allow-scripts"
      referrerpolicy="no-referrer"
      :title="`HTML 沙箱预览：${props.filename}`"
      :srcdoc="props.htmlText"
      data-testid="preview-html-iframe"
    />
  </div>
</template>
