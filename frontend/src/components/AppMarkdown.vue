<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";

import { renderSafeMarkdown } from "./markdown";

const props = withDefaults(
  defineProps<{
    content: string;
    streaming?: boolean;
  }>(),
  {
    streaming: false,
  },
);

const sanitizedHtml = ref(renderSafeMarkdown(props.content));
let pendingFrameId: number | null = null;

function cancelScheduledFrame(): void {
  if (
    pendingFrameId !== null &&
    typeof window !== "undefined" &&
    typeof window.cancelAnimationFrame === "function"
  ) {
    window.cancelAnimationFrame(pendingFrameId);
    pendingFrameId = null;
  }
}

watch(
  () => [props.content, props.streaming] as const,
  ([nextContent, isStreaming]) => {
    if (
      !isStreaming ||
      typeof window === "undefined" ||
      typeof window.requestAnimationFrame !== "function"
    ) {
      cancelScheduledFrame();
      sanitizedHtml.value = renderSafeMarkdown(nextContent);
      return;
    }
    if (pendingFrameId !== null) {
      return;
    }
    pendingFrameId = window.requestAnimationFrame(() => {
      pendingFrameId = null;
      sanitizedHtml.value = renderSafeMarkdown(props.content);
    });
  },
);

onBeforeUnmount(() => {
  cancelScheduledFrame();
});
</script>

<template>
  <div
    class="app-markdown"
    :class="{ 'app-markdown--streaming': props.streaming }"
    v-html="sanitizedHtml"
  ></div>
</template>
