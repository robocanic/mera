<script setup lang="ts">
import { ExternalLink } from "@lucide/vue";

import type { FileSummary } from "@/types";

const props = defineProps<{
  file: FileSummary;
  inlineUrl: string;
}>();
</script>

<template>
  <div class="preview-pdf" data-testid="preview-pdf">
    <div class="preview-toolbar">
      <a
        class="secondary-button preview-toolbar__btn"
        :href="props.inlineUrl"
        target="_blank"
        rel="noopener noreferrer"
      >
        <ExternalLink :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>在新标签页打开</span>
      </a>
    </div>
    <iframe
      class="preview-pdf__frame"
      :src="props.inlineUrl"
      :title="`PDF 预览：${props.file.filename}`"
      data-testid="preview-pdf-iframe"
    />
  </div>
</template>
