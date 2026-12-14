<script setup lang="ts">
import { computed } from "vue";
import { AlertCircle } from "@lucide/vue";

import { resolveCodeError } from "@/errors";
import type {
  ConversationError,
  EntityId,
  FileSummary,
  TurnStatus,
  TurnUsage,
} from "@/types";

import {
  buildAgentLoopSegments,
  extractCopyableReplyText,
} from "./agent-loop-segments";
import type { MessageListAgentLoopItem } from "./message-list-model";
import AppAgentLoopActions from "./AppAgentLoopActions.vue";
import AppBrandMark from "./AppBrandMark.vue";
import AppFileCard from "./AppFileCard.vue";
import AppMarkdown from "./AppMarkdown.vue";
import AppToolStepGroup from "./AppToolStepGroup.vue";

const props = withDefaults(
  defineProps<{
    turnId?: EntityId;
    requestMessageId: string;
    items: readonly MessageListAgentLoopItem[];
    artifacts?: readonly FileSummary[];
    activeFileId?: EntityId | null;
    streaming: boolean;
    turnStatus?: TurnStatus;
    error?: ConversationError | null;
    usage?: TurnUsage | null;
  }>(),
  {
    turnId: "",
    artifacts: () => [],
    activeFileId: null,
    turnStatus: "completed",
    error: null,
    usage: null,
  },
);

const emit = defineEmits<{
  previewFile: [file: FileSummary];
}>();

const segments = computed(() =>
  buildAgentLoopSegments({
    items: props.items,
    artifacts: props.artifacts,
    streaming: props.streaming,
  }),
);

const copyableText = computed(() => extractCopyableReplyText(props.items));

const resolvedErrorMessage = computed(() =>
  props.error === null
    ? null
    : resolveCodeError(props.error.code, "turn_execution").message,
);
</script>

<template>
  <article
    class="agent-loop"
    aria-label="麦芽的本轮回复"
    :data-turn-id="props.turnId || undefined"
    :data-request-message-id="props.requestMessageId"
    :data-turn-status="props.turnStatus"
    data-testid="agent-loop"
  >
    <div class="agent-loop__content">
          <span class="agent-loop__label">
            <AppBrandMark
              size="xs"
              :mood="props.streaming ? 'thinking' : 'static'"
            />
            <span>麦芽</span>
          </span>
          <template v-for="segment in segments" :key="segment.key">
            <section
              v-if="segment.kind === 'assistant'"
              class="agent-loop__message"
              :data-message-id="segment.item.messageId"
            >
              <AppMarkdown
                v-if="segment.item.content.length > 0"
                :content="segment.item.content"
                :streaming="segment.item.streaming"
              />
              <p v-else-if="segment.item.streaming" class="agent-loop__pending">
                正在思考<span aria-hidden="true">…</span>
              </p>
            </section>
            <AppToolStepGroup
              v-else-if="segment.kind === 'tools'"
              :tools="segment.tools"
            />
            <div
              v-else
              class="agent-loop__file-grid"
              :class="{
                'agent-loop__file-grid--single': segment.cards.length === 1,
              }"
            >
              <AppFileCard
                v-for="card in segment.cards"
                :key="card.key"
                :state="card.state"
                :file="card.file"
                :filename="card.filename"
                :error-message="card.errorMessage"
                :active="
                  card.file !== null && props.activeFileId === card.file.id
                "
                @preview="emit('previewFile', $event)"
              />
            </div>
          </template>
          <p
            v-if="props.streaming && props.items.length === 0"
            class="agent-loop__pending"
          >
            正在思考<span aria-hidden="true">…</span>
          </p>
          <div
            v-if="resolvedErrorMessage !== null"
            class="agent-loop__error"
            role="alert"
            data-testid="turn-error"
          >
            <AlertCircle
              class="agent-loop__error-icon"
              :size="15"
              :stroke-width="1.9"
              aria-hidden="true"
            />
            <span class="agent-loop__error-message">{{
              resolvedErrorMessage
            }}</span>
          </div>
          <AppAgentLoopActions
            :copyable-text="copyableText"
            :usage="props.usage"
            :streaming="props.streaming"
          />
          <span v-if="props.streaming" class="visually-hidden" role="status">
            麦芽正在生成回复
          </span>
    </div>
  </article>
</template>
