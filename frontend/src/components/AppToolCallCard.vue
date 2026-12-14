<script setup lang="ts">
import { computed, ref } from "vue";
import type { Component } from "vue";
import {
  AlertCircle,
  Check,
  ChevronRight,
  FilePenLine,
  FilePlus2,
  FileText,
  FolderSearch,
  Globe,
  Loader2,
  Search,
  Terminal,
  Wrench,
} from "@lucide/vue";

import { resolveCodeError } from "@/errors";
import type { ToolDisplayStatus } from "@/stores";

import {
  buildToolPresentation,
  extractToolEnvelopeError,
  type ToolIconKind,
} from "./tool-presentation";

const props = withDefaults(
  defineProps<{
    toolCallId: string;
    name: string;
    argumentsText?: string;
    result?: string | null;
    status: ToolDisplayStatus;
    errorCode?: string | null;
  }>(),
  {
    argumentsText: "",
    result: null,
    errorCode: null,
  },
);

const detailsOpen = ref(false);

const statusLabels: Readonly<Record<ToolDisplayStatus, string>> = {
  pending: "等待执行",
  started: "执行中",
  completed: "已完成",
  failed: "失败",
};

const iconComponents: Readonly<Record<ToolIconKind, Component>> = {
  terminal: Terminal,
  "file-read": FileText,
  "file-write": FilePlus2,
  "file-edit": FilePenLine,
  "folder-search": FolderSearch,
  search: Search,
  globe: Globe,
  wrench: Wrench,
};

const presentation = computed(() =>
  buildToolPresentation({
    name: props.name,
    argumentsText: props.argumentsText,
    result: props.result,
  }),
);

const toolIconComponent = computed(
  () => iconComponents[presentation.value.icon],
);

const envelopeError = computed(() => extractToolEnvelopeError(props.result));

const effectiveStatus = computed<ToolDisplayStatus>(() =>
  props.status === "completed" && envelopeError.value !== null
    ? "failed"
    : props.status,
);

const resolvedErrorMessage = computed(() => {
  if (effectiveStatus.value !== "failed" && props.errorCode === null) {
    return null;
  }
  const code =
    props.errorCode ?? envelopeError.value?.code ?? "tool_execution_failed";
  return resolveCodeError(code, "tool_execution").message;
});

const hasDetails = computed(
  () =>
    presentation.value.sections.length > 0 ||
    resolvedErrorMessage.value !== null,
);

function toggleDetails(): void {
  if (!hasDetails.value) {
    return;
  }
  detailsOpen.value = !detailsOpen.value;
}
</script>

<template>
  <article
    class="tool-card"
    :class="[
      `tool-card--${effectiveStatus}`,
      { 'tool-card--open': detailsOpen },
    ]"
    :aria-label="`${presentation.label}：${statusLabels[effectiveStatus]}`"
    :data-tool-call-id="props.toolCallId"
    data-testid="tool-card"
  >
    <component
      :is="hasDetails ? 'button' : 'div'"
      :type="hasDetails ? 'button' : undefined"
      class="tool-card__row"
      :class="{ 'tool-card__row--interactive': hasDetails }"
      :aria-expanded="hasDetails ? detailsOpen : undefined"
      @click="toggleDetails"
    >
      <span class="tool-card__icon" aria-hidden="true">
        <Loader2
          v-if="effectiveStatus === 'pending' || effectiveStatus === 'started'"
          class="tool-card__spinner"
          :size="14"
          :stroke-width="2"
        />
        <AlertCircle
          v-else-if="effectiveStatus === 'failed'"
          :size="14"
          :stroke-width="2"
        />
        <component
          :is="toolIconComponent"
          v-else
          :size="14"
          :stroke-width="1.8"
        />
      </span>

      <span class="tool-card__summary">
        <strong class="tool-card__name">{{ presentation.label }}</strong>
        <code
          v-if="presentation.target !== null"
          class="tool-card__target"
          :title="presentation.target"
        >
          {{ presentation.target }}
        </code>
      </span>

      <span class="tool-card__trailing">
        <span v-if="presentation.meta !== null" class="tool-card__meta">
          {{ presentation.meta }}
        </span>

        <span
          v-if="effectiveStatus === 'completed'"
          class="tool-card__done-mark"
          role="status"
          :title="statusLabels.completed"
        >
          <Check :size="13" :stroke-width="2.3" aria-hidden="true" />
          <span class="visually-hidden">{{ statusLabels.completed }}</span>
        </span>
        <span v-else class="tool-card__status" role="status">
          {{ statusLabels[effectiveStatus] }}
        </span>

        <span v-if="hasDetails" class="tool-card__details-cue">
          <span class="tool-card__details-label">{{
            detailsOpen ? "收起详情" : "查看详情"
          }}</span>
          <ChevronRight
            class="tool-card__details-chevron"
            :size="13"
            :stroke-width="1.8"
            aria-hidden="true"
          />
        </span>
      </span>
    </component>

    <div
      v-if="hasDetails"
      class="tool-card__details"
      :class="{ 'tool-card__details--open': detailsOpen }"
    >
      <div class="tool-card__drawer" :aria-hidden="!detailsOpen">
        <div class="tool-card__drawer-inner">
          <div class="tool-card__sections">
            <div
              v-for="(section, idx) in presentation.sections"
              :key="`${section.label}-${idx}`"
              class="tool-card__section"
              :class="{
                'tool-card__section--danger': section.tone === 'danger',
              }"
            >
              <span class="tool-card__section-label">{{ section.label }}</span>
              <pre>{{ section.content }}</pre>
            </div>
            <p v-if="resolvedErrorMessage" class="tool-card__error" role="alert">
              {{ resolvedErrorMessage }}
            </p>
          </div>
        </div>
      </div>
    </div>
    <span class="visually-hidden">工具调用 ID：{{ props.toolCallId }}</span>
  </article>
</template>
