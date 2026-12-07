<script setup lang="ts">
import { computed } from "vue";

import type { FileSummary } from "@/types";

import { isAudioFile } from "./resolve-preview";

const props = defineProps<{
  file: FileSummary;
  inlineUrl: string;
}>();

const audioOnly = computed(() =>
  isAudioFile(props.file.mime_type, props.file.filename),
);
</script>

<template>
  <div class="preview-media" data-testid="preview-media">
    <audio
      v-if="audioOnly"
      controls
      preload="metadata"
      class="preview-media__audio"
      :src="props.inlineUrl"
      :aria-label="`播放音频 ${props.file.filename}`"
    />
    <video
      v-else
      controls
      playsinline
      preload="metadata"
      class="preview-media__video"
      :src="props.inlineUrl"
      :aria-label="`播放视频 ${props.file.filename}`"
    />
  </div>
</template>
