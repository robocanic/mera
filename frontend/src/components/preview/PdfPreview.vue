<script setup lang="ts">
import { ref, watch } from "vue";
import { Download, ExternalLink } from "@lucide/vue";

import type { FileSummary } from "@/types";

const props = withDefaults(
  defineProps<{
    file: FileSummary;
    inlineUrl: string;
    downloadUrl?: string;
  }>(),
  {
    downloadUrl: "",
  },
);

const loading = ref(true);

watch(
  () => props.file.id,
  () => {
    loading.value = true;
  },
);
</script>

<template>
  <div class="preview-pdf" data-testid="preview-pdf">
    <div class="preview-toolbar">
      <div class="preview-toolbar__group">
        <a
          class="secondary-button preview-toolbar__btn"
          :href="props.inlineUrl"
          target="_blank"
          rel="noopener noreferrer"
        >
          <ExternalLink :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>在新标签页打开</span>
        </a>
        <a
          v-if="props.downloadUrl"
          class="secondary-button preview-toolbar__btn"
          :href="props.downloadUrl"
          :download="props.file.filename"
        >
          <Download :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>下载 PDF</span>
        </a>
      </div>
      <span class="preview-pdf__hint">移动浏览器若无法滚动，可新标签页打开</span>
    </div>
    <div class="preview-pdf__stage">
      <div
        v-if="loading"
        class="preview-skeleton preview-pdf__skeleton"
        role="status"
        aria-label="正在加载 PDF"
      >
        <span class="visually-hidden">正在加载 PDF…</span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 60%"></span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 100%"></span>
        <span class="mera-skeleton mera-skeleton--line" style="width: 94%"></span>
      </div>
      <iframe
        class="preview-pdf__frame"
        :src="props.inlineUrl"
        :title="`PDF 预览：${props.file.filename}`"
        data-testid="preview-pdf-iframe"
        @load="loading = false"
      />
    </div>
  </div>
</template>
