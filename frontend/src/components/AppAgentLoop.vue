<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { AlertCircle, Check, Copy, Info } from "@lucide/vue";

import { notifyError, resolveCodeError } from "@/errors";
import type {
  ConversationError,
  EntityId,
  FileSummary,
  TurnStatus,
  TurnUsage,
} from "@/types";

import type {
  MessageListAgentLoopItem,
  MessageListAssistantItem,
  MessageListToolEntry,
} from "./message-list-model";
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
    streaming: boolean;
    turnStatus?: TurnStatus;
    error?: ConversationError | null;
    usage?: TurnUsage | null;
  }>(),
  {
    turnId: "",
    artifacts: () => [],
    turnStatus: "completed",
    error: null,
    usage: null,
  },
);

const emit = defineEmits<{
  previewFile: [file: FileSummary];
}>();

type AssistantSegment = Readonly<{
  kind: "assistant";
  key: string;
  item: MessageListAssistantItem;
}>;

type ToolSegment = Readonly<{
  kind: "tools";
  key: string;
  tools: readonly MessageListToolEntry[];
}>;

type FileCardSegment = Readonly<{
  kind: "file-card";
  key: string;
  state: "saving" | "ready" | "failed";
  file: FileSummary | null;
  filename: string | null;
  errorMessage: string | null;
}>;

type AgentLoopSegment = AssistantSegment | ToolSegment | FileCardSegment;

const copied = ref(false);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

function parsePersistTargetFilename(argumentsText: string): string | null {
  try {
    const parsed: unknown = JSON.parse(argumentsText);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return null;
    }
    const record = parsed as Record<string, unknown>;
    if (typeof record.filename === "string" && record.filename.trim().length > 0) {
      return record.filename.trim();
    }
    if (typeof record.path === "string" && record.path.trim().length > 0) {
      const normalized = record.path.trim().replace(/\\/gu, "/");
      const parts = normalized.split("/").filter((part) => part.length > 0);
      return parts[parts.length - 1] ?? null;
    }
  } catch {
    return null;
  }
  return null;
}

function parsePersistResultEnvelope(
  resultText: string | null,
): Readonly<{ ok: boolean; fileId: string | null; errorCode: string | null }> | null {
  if (resultText === null) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(resultText);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return null;
    }
    const record = parsed as Record<string, unknown>;
    if (record.ok === true) {
      const data =
        typeof record.data === "object" && record.data !== null
          ? (record.data as Record<string, unknown>)
          : null;
      return {
        ok: true,
        fileId: typeof data?.file_id === "string" ? data.file_id : null,
        errorCode: null,
      };
    }
    if (record.ok === false) {
      const error =
        typeof record.error === "object" && record.error !== null
          ? (record.error as Record<string, unknown>)
          : null;
      return {
        ok: false,
        fileId: null,
        errorCode: typeof error?.code === "string" ? error.code : "tool_execution_failed",
      };
    }
  } catch {
    return null;
  }
  return null;
}

const segments = computed<readonly AgentLoopSegment[]>(() => {
  const result: AgentLoopSegment[] = [];
  let pendingTools: MessageListToolEntry[] = [];
  const artifactsByToolCallId = new Map<string, FileSummary>();
  const artifactsById = new Map<string, FileSummary>();
  for (const artifact of props.artifacts) {
    artifactsById.set(artifact.id, artifact);
    if (artifact.tool_call_id !== null) {
      artifactsByToolCallId.set(artifact.tool_call_id, artifact);
    }
  }
  const renderedArtifactIds = new Set<string>();

  function flushTools(): void {
    const first = pendingTools[0];
    if (first === undefined) {
      return;
    }
    result.push({
      kind: "tools",
      key: `tool-group:${first.toolCallId}`,
      tools: pendingTools,
    });
    pendingTools = [];
  }

  for (const item of props.items) {
    if (item.kind === "tool") {
      if (item.name === "persist_and_show_file") {
        flushTools();
        const envelope = parsePersistResultEnvelope(item.result);
        const matchedArtifact =
          artifactsByToolCallId.get(item.toolCallId) ??
          (envelope?.fileId !== null && envelope?.fileId !== undefined
            ? artifactsById.get(envelope.fileId)
            : undefined) ??
          null;
        if (matchedArtifact !== null) {
          renderedArtifactIds.add(matchedArtifact.id);
          result.push({
            kind: "file-card",
            key: `file-card:${item.toolCallId}`,
            state: "ready",
            file: matchedArtifact,
            filename: matchedArtifact.filename,
            errorMessage: null,
          });
        } else if (
          item.status === "failed" ||
          (envelope !== null && !envelope.ok)
        ) {
          const code = item.errorCode ?? envelope?.errorCode ?? "tool_execution_failed";
          result.push({
            kind: "file-card",
            key: `file-card:${item.toolCallId}`,
            state: "failed",
            file: null,
            filename: parsePersistTargetFilename(item.argumentsText),
            errorMessage: resolveCodeError(code, "tool_execution").message,
          });
        } else if (
          props.streaming &&
          (item.status === "pending" ||
            item.status === "started" ||
            envelope === null)
        ) {
          result.push({
            kind: "file-card",
            key: `file-card:${item.toolCallId}`,
            state: "saving",
            file: null,
            filename: parsePersistTargetFilename(item.argumentsText),
            errorMessage: null,
          });
        } else {
          result.push({
            kind: "file-card",
            key: `file-card:${item.toolCallId}`,
            state: "failed",
            file: null,
            filename: parsePersistTargetFilename(item.argumentsText),
            errorMessage: "文件已删除或不可用",
          });
        }
        continue;
      }
      pendingTools.push(item);
      continue;
    }
    flushTools();
    result.push({ kind: "assistant", key: item.key, item });
  }
  flushTools();

  for (const artifact of props.artifacts) {
    if (renderedArtifactIds.has(artifact.id)) {
      continue;
    }
    result.push({
      kind: "file-card",
      key: `artifact:${artifact.id}`,
      state: "ready",
      file: artifact,
      filename: artifact.filename,
      errorMessage: null,
    });
  }
  return result;
});

const copyableText = computed(() =>
  props.items
    .filter(
      (item): item is MessageListAssistantItem =>
        item.kind === "assistant" && item.content.trim().length > 0,
    )
    .map((item) => item.content.trim())
    .join("\n\n"),
);

const resolvedErrorMessage = computed(() =>
  props.error === null
    ? null
    : resolveCodeError(props.error.code, "turn_execution").message,
);

async function copyReply(): Promise<void> {
  const text = copyableText.value;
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
  <article
    class="agent-loop"
    aria-label="麦芽的本轮回复"
    :data-turn-id="props.turnId || undefined"
    :data-request-message-id="props.requestMessageId"
    :data-turn-status="props.turnStatus"
    data-testid="agent-loop"
  >
    <Bubble placement="start" variant="borderless" max-width="100%" no-style>
      <template #content>
        <div class="agent-loop__content">
          <span class="agent-loop__label">
            <AppBrandMark size="xs" :mood="props.streaming ? 'thinking' : 'static'" />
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
            <div v-else class="agent-loop__file-card">
              <AppFileCard
                :state="segment.state"
                :file="segment.file"
                :filename="segment.filename"
                :error-message="segment.errorMessage"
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
            <span class="agent-loop__error-message">{{ resolvedErrorMessage }}</span>
          </div>
          <div
            v-if="(!props.streaming && copyableText.length > 0) || props.usage !== null"
            class="agent-loop__actions"
          >
            <button
              v-if="!props.streaming && copyableText.length > 0"
              type="button"
              class="agent-loop__icon-action"
              :class="{ 'agent-loop__icon-action--copied': copied }"
              :aria-label="copied ? '已复制回复内容' : '复制本条回复'"
              @click="copyReply"
            >
              <Check
                v-if="copied"
                :size="15"
                :stroke-width="2"
                aria-hidden="true"
              />
              <Copy
                v-else
                :size="15"
                :stroke-width="1.75"
                aria-hidden="true"
              />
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
          <span v-if="props.streaming" class="visually-hidden" role="status">
            麦芽正在生成回复
          </span>
        </div>
      </template>
    </Bubble>
  </article>
</template>
