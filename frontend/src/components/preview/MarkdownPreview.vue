<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { Check, Code2, Copy, Eye } from "@lucide/vue";

import AppMarkdown from "@/components/AppMarkdown.vue";
import { notifyError } from "@/errors";

const props = defineProps<{
  text: string;
  truncated?: boolean;
  downloadUrl: string;
  filename: string;
}>();

const showSource = ref(false);
const copied = ref(false);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

async function copyText(): Promise<void> {
  if (typeof navigator === "undefined" || !navigator.clipboard) {
    notifyError(new Error("Clipboard unavailable"), "copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(props.text);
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
  <div class="preview-markdown" data-testid="preview-markdown">
    <div class="preview-toolbar">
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
        type="button"
        class="secondary-button preview-toolbar__btn"
        @click="copyText"
      >
        <Check v-if="copied" :size="14" :stroke-width="2" aria-hidden="true" />
        <Copy v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>{{ copied ? "已复制" : "复制" }}</span>
      </button>
    </div>

    <div v-if="props.truncated" class="preview-notice" role="status">
      <span>文档超过 1 MB，仅预览前 1 MB 内容。</span>
      <a :href="props.downloadUrl" :download="props.filename">下载完整文件</a>
    </div>

    <pre v-if="showSource" class="preview-code__pre"><code>{{ props.text }}</code></pre>
    <div v-else class="preview-markdown__rendered">
      <AppMarkdown :content="props.text" />
    </div>
  </div>
</template>
