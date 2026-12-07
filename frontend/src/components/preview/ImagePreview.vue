<script setup lang="ts">
import { ref } from "vue";
import { ZoomIn, ZoomOut } from "@lucide/vue";

import type { FileSummary } from "@/types";

const props = defineProps<{
  file: FileSummary;
  inlineUrl: string;
}>();

const zoomed = ref(false);
</script>

<template>
  <div class="preview-image" data-testid="preview-image">
    <div class="preview-toolbar">
      <button
        type="button"
        class="secondary-button preview-toolbar__btn"
        :aria-pressed="zoomed"
        @click="zoomed = !zoomed"
      >
        <ZoomOut v-if="zoomed" :size="14" :stroke-width="1.8" aria-hidden="true" />
        <ZoomIn v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>{{ zoomed ? "适应窗口" : "原始尺寸" }}</span>
      </button>
    </div>
    <div
      class="preview-image__stage"
      :class="{ 'preview-image__stage--zoomed': zoomed }"
    >
      <img
        :src="props.inlineUrl"
        :alt="props.file.filename"
        class="preview-image__img"
        loading="lazy"
      />
    </div>
  </div>
</template>
