<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { Check, Copy, Info } from "@lucide/vue";

import { notifyError } from "@/errors";
import type { TurnUsage } from "@/types";

const props = withDefaults(
  defineProps<{
    copyableText: string;
    usage?: TurnUsage | null;
    streaming: boolean;
  }>(),
  {
    usage: null,
  },
);

const copied = ref(false);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

const visible = computed(
  () =>
    !props.streaming &&
    (props.copyableText.length > 0 || props.usage !== null),
);

async function copyReply(): Promise<void> {
  const text = props.copyableText;
  if (text.length === 0) {
    return;
  }
  if (typeof navigator === "undefined" || !navigator.clipboard) {
    notifyError(new Error("Clipboard unavailable"), "copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    copied.value = true;
    if (copyResetTimer !== null) {
      clearTimeout(copyResetTimer);
    }
    copyResetTimer = setTimeout(() => {
      copied.value = false;
      copyResetTimer = null;
    }, 1800);
  } catch (error: unknown) {
    copied.value = false;
    notifyError(error, "copy");
  }
}

onBeforeUnmount(() => {
  if (copyResetTimer !== null) {
    clearTimeout(copyResetTimer);
  }
});
</script>

<template>
  <div v-if="visible" class="agent-loop__actions">
    <button
      v-if="props.copyableText.length > 0"
      type="button"
      class="agent-loop__icon-action"
      :class="{ 'agent-loop__icon-action--copied': copied }"
      :aria-label="copied ? '已复制回复内容' : '复制本条回复'"
      @click="copyReply"
    >
      <Check v-if="copied" :size="15" :stroke-width="2" aria-hidden="true" />
      <Copy v-else :size="15" :stroke-width="1.75" aria-hidden="true" />
      <span class="agent-loop__tooltip" role="tooltip">
        {{ copied ? "已复制" : "复制回复" }}
      </span>
    </button>
    <footer
      v-if="props.usage !== null"
      class="agent-loop__icon-action agent-loop__usage"
      tabindex="0"
      data-testid="turn-token-usage"
      aria-live="off"
      :aria-label="`Token 用量：共 ${props.usage.total_tokens}（输入 ${props.usage.input_tokens}，输出 ${props.usage.output_tokens}）`"
    >
      <Info :size="15" :stroke-width="1.75" aria-hidden="true" />
      <span class="agent-loop__tooltip" role="tooltip">
        {{
          `${props.usage.total_tokens} tokens · 输入 ${props.usage.input_tokens} / 输出 ${props.usage.output_tokens}`
        }}
      </span>
    </footer>
  </div>
</template>
