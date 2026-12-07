<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { Check, Copy } from "@lucide/vue";

import { notifyError } from "@/errors";

import { isJsonFile } from "./resolve-preview";

const props = defineProps<{
  text: string;
  mimeType: string;
  filename: string;
  truncated?: boolean;
  downloadUrl: string;
}>();

const copied = ref(false);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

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

async function copyText(): Promise<void> {
  if (typeof navigator === "undefined" || !navigator.clipboard) {
    notifyError(new Error("Clipboard unavailable"), "copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(displayText.value);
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
  <div class="preview-code" data-testid="preview-code">
    <div class="preview-toolbar">
      <button
        type="button"
        class="secondary-button preview-toolbar__btn"
        @click="copyText"
      >
        <Check v-if="copied" :size="14" :stroke-width="2" aria-hidden="true" />
        <Copy v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>{{ copied ? "已复制" : "复制内容" }}</span>
      </button>
    </div>

    <div v-if="props.truncated" class="preview-notice" role="status" data-testid="preview-truncated">
      <span>文件超过 1 MB，已截断展示前 1 MB 内容。</span>
      <a :href="props.downloadUrl" :download="props.filename">下载完整文件</a>
    </div>

    <pre class="preview-code__pre"><code>{{ displayText }}</code></pre>
  </div>
</template>
