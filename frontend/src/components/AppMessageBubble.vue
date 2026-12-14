<script setup lang="ts">
import { computed, ref, watch } from "vue";

import { buildFileContentUrl } from "@/api";
import type { EntityId, FileSummary } from "@/types";

import AppFileCard from "./AppFileCard.vue";
import AppMarkdown from "./AppMarkdown.vue";

const props = withDefaults(
  defineProps<{
    messageId: string;
    content: string | null;
    attachments?: readonly FileSummary[];
    activeFileId?: EntityId | null;
  }>(),
  {
    attachments: () => [],
    activeFileId: null,
  },
);

const emit = defineEmits<{
  previewFile: [file: FileSummary];
}>();

const failedImageIds = ref<Set<EntityId>>(new Set());

watch(
  () => props.messageId,
  () => {
    failedImageIds.value = new Set();
  },
);

function isRenderableImage(file: FileSummary): boolean {
  return (
    file.mime_type.toLowerCase().startsWith("image/") &&
    !failedImageIds.value.has(file.id)
  );
}

function markImageFailed(fileId: EntityId): void {
  const next = new Set(failedImageIds.value);
  next.add(fileId);
  failedImageIds.value = next;
}

const imageAttachments = computed(() =>
  props.attachments.filter((file) => isRenderableImage(file)),
);
const fileAttachments = computed(() =>
  props.attachments.filter((file) => !isRenderableImage(file)),
);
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
    <div class="message-bubble__frame">
      <div class="message-bubble__stack">
          <div
            v-if="imageAttachments.length > 0"
            class="message-bubble__images"
            :class="{
              'message-bubble__images--multi': imageAttachments.length > 1,
            }"
          >
            <div
              v-for="image in imageAttachments"
              :key="image.id"
              class="message-bubble__image-tile"
              :class="{
                'message-bubble__image-tile--active':
                  props.activeFileId === image.id,
              }"
              :data-file-id="image.id"
              data-file-state="ready"
              data-testid="file-card"
            >
              <button
                type="button"
                class="message-bubble__image-trigger"
                :aria-label="`预览图片 ${image.filename}`"
                :aria-current="props.activeFileId === image.id ? 'true' : undefined"
                :title="image.filename"
                data-testid="file-card-trigger"
                @click="emit('previewFile', image)"
              >
                <img
                  :src="buildFileContentUrl(image.id, 'inline')"
                  :alt="image.filename"
                  class="message-bubble__image"
                  loading="lazy"
                  @error="markImageFailed(image.id)"
                />
              </button>
            </div>
          </div>

          <div
            v-if="fileAttachments.length > 0"
            class="message-bubble__attachments"
          >
            <AppFileCard
              v-for="file in fileAttachments"
              :key="file.id"
              :file="file"
              state="ready"
              compact
              :active="props.activeFileId === file.id"
              @preview="emit('previewFile', $event)"
            />
          </div>

          <div v-if="hasText && props.content" class="message-bubble__surface">
            <AppMarkdown :content="props.content" />
          </div>

          <div
            v-else-if="isDeletedAttachmentsOnly"
            class="message-bubble__surface message-bubble__surface--muted"
          >
            <p
              class="message-bubble__deleted-attachments"
              data-testid="deleted-attachments-notice"
            >
              附件已删除
            </p>
          </div>
      </div>
    </div>
  </article>
</template>
