<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { Check, Code2, Copy, Eye, Monitor, Smartphone, Sun } from "@lucide/vue";

import { notifyError, notifyToast } from "@/errors";
import type { EntityId } from "@/types";

import { injectSandboxCsp } from "./html-sandbox";
import { getPreviewUiState, patchPreviewUiState } from "./preview-cache";

const props = withDefaults(
  defineProps<{
    fileId?: EntityId | null;
    htmlText: string;
    filename: string;
    truncated?: boolean;
    downloadUrl?: string;
  }>(),
  {
    fileId: null,
    truncated: false,
    downloadUrl: "",
  },
);

const showSource = ref(false);
const viewport = ref<"fluid" | "mobile">("fluid");
const paper = ref<"light" | "dark">("light");
const copied = ref(false);
const sandboxSrcdoc = computed(() => injectSandboxCsp(props.htmlText));
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

watch(
  () => props.fileId,
  (id) => {
    if (id === null) {
      return;
    }
    const saved = getPreviewUiState(id);
    showSource.value = saved.htmlShowSource ?? false;
    viewport.value = saved.htmlViewport ?? "fluid";
    paper.value = saved.htmlPaper ?? "light";
  },
  { immediate: true },
);

watch([showSource, viewport, paper], ([nextSource, nextViewport, nextPaper]) => {
  if (props.fileId !== null) {
    patchPreviewUiState(props.fileId, {
      htmlShowSource: nextSource,
      htmlViewport: nextViewport,
      htmlPaper: nextPaper,
    });
  }
});

async function copySource(): Promise<void> {
  if (typeof navigator === "undefined" || !navigator.clipboard) {
    notifyError(new Error("Clipboard unavailable"), "copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(props.htmlText);
    copied.value = true;
    if (props.truncated) {
      notifyToast("已复制前 1 MB 预览源码，完整内容请下载文件。", "info");
    }
    if (copyResetTimer !== null) {
      clearTimeout(copyResetTimer);
    }
    copyResetTimer = setTimeout(() => {
      copied.value = false;
      copyResetTimer = null;
    }, 1500);
  } catch (error: unknown) {
    notifyError(error, "copy");
  }
}

onBeforeUnmount(() => {
  if (copyResetTimer !== null) {
    clearTimeout(copyResetTimer);
    copyResetTimer = null;
  }
});
</script>

<template>
  <div class="preview-html" data-testid="preview-html">
    <div class="preview-toolbar">
      <div class="preview-toolbar__group">
        <button
          type="button"
          class="secondary-button preview-toolbar__btn"
          :aria-pressed="showSource"
          data-testid="preview-html-toggle-source"
          @click="showSource = !showSource"
        >
          <Eye v-if="showSource" :size="14" :stroke-width="1.8" aria-hidden="true" />
          <Code2 v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>{{ showSource ? "沙箱预览" : "HTML 源码" }}</span>
        </button>

        <template v-if="!showSource">
          <button
            type="button"
            class="secondary-button preview-toolbar__btn"
            :class="{ 'preview-toolbar__btn--active': viewport === 'fluid' }"
            :aria-pressed="viewport === 'fluid'"
            data-testid="preview-html-viewport-fluid"
            @click="viewport = 'fluid'"
          >
            <Monitor :size="14" :stroke-width="1.8" aria-hidden="true" />
            <span>自适应</span>
          </button>
          <button
            type="button"
            class="secondary-button preview-toolbar__btn"
            :class="{ 'preview-toolbar__btn--active': viewport === 'mobile' }"
            :aria-pressed="viewport === 'mobile'"
            data-testid="preview-html-viewport-mobile"
            @click="viewport = 'mobile'"
          >
            <Smartphone :size="14" :stroke-width="1.8" aria-hidden="true" />
            <span>手机 375px</span>
          </button>
          <button
            type="button"
            class="secondary-button preview-toolbar__btn"
            :aria-pressed="paper === 'dark'"
            title="切换画布底色"
            data-testid="preview-html-paper-toggle"
            @click="paper = paper === 'light' ? 'dark' : 'light'"
          >
            <Sun :size="14" :stroke-width="1.8" aria-hidden="true" />
            <span>{{ paper === "light" ? "白纸底" : "深色底" }}</span>
          </button>
        </template>
      </div>

      <button
        type="button"
        class="secondary-button preview-toolbar__btn"
        @click="copySource"
      >
        <Check v-if="copied" :size="14" :stroke-width="2" aria-hidden="true" />
        <Copy v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        <span>
          {{ copied ? "已复制" : props.truncated ? "复制已预览源码" : "复制源码" }}
        </span>
      </button>
    </div>

    <div v-if="props.truncated" class="preview-notice" role="status">
      <span>HTML 文件超过 1 MB，已截断展示前 1 MB 内容。</span>
      <a
        v-if="props.downloadUrl"
        :href="props.downloadUrl"
        :download="props.filename"
      >
        下载完整文件
      </a>
    </div>

    <pre v-if="showSource" class="preview-code__pre preview-code__pre--wrap"><code>{{ props.htmlText }}</code></pre>
    <div
      v-else
      class="preview-html__stage"
      :class="{ 'preview-html__stage--mobile': viewport === 'mobile' }"
    >
      <iframe
        class="preview-html__frame"
        :class="[
          `preview-html__frame--paper-${paper}`,
          { 'preview-html__frame--mobile': viewport === 'mobile' },
        ]"
        sandbox="allow-scripts"
        referrerpolicy="no-referrer"
        :title="`HTML 沙箱预览：${props.filename}`"
        :srcdoc="sandboxSrcdoc"
        data-testid="preview-html-iframe"
      />
    </div>
  </div>
</template>
