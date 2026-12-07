<script setup lang="ts">
import { computed } from "vue";

import type { FileSummary } from "@/types";

import AppFileCard from "./AppFileCard.vue";
import AppMarkdown from "./AppMarkdown.vue";

const props = withDefaults(
  defineProps<{
    messageId: string;
    content: string | null;
    attachments?: readonly FileSummary[];
  }>(),
  {
    attachments: () => [],
  },
);

const emit = defineEmits<{
  previewFile: [file: FileSummary];
}>();

const hasText = computed(
  () => props.content !== null && props.content.trim().length > 0,
);
const hasAttachments = computed(() => props.attachments.length > 0);
const isDeletedAttachmentsOnly = computed(
  () => !hasText.value && !hasAttachments.value,
);
</script>

<template>
  <article
    class="message-bubble message-bubble--user"
    aria-label="你的消息"
    :data-message-id="props.messageId"
    data-testid="message"
  >
    <Bubble
      placement="end"
      variant="filled"
      max-width="min(50rem, 100%)"
      no-style
    >
      <template #content>
        <div class="message-bubble__surface">
          <div v-if="hasAttachments" class="message-bubble__attachments">
            <AppFileCard
              v-for="file in props.attachments"
              :key="file.id"
              :file="file"
              state="ready"
              compact
              @preview="emit('previewFile', $event)"
            />
          </div>
          <AppMarkdown v-if="hasText && props.content" :content="props.content" />
          <p
            v-else-if="isDeletedAttachmentsOnly"
            class="message-bubble__deleted-attachments"
            data-testid="deleted-attachments-notice"
          >
            附件已删除
          </p>
        </div>
      </template>
    </Bubble>
  </article>
</template>
