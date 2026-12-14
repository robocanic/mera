<script setup lang="ts">
import { computed } from "vue";
import { Download, File as FileIcon } from "@lucide/vue";

import type { FileSummary } from "@/types";
import { formatBytes } from "@/utils/format";

const props = withDefaults(
  defineProps<{
    file: FileSummary;
    downloadUrl: string;
    notice?: string | null;
  }>(),
  {
    notice: null,
  },
);

const sizeText = computed(() => formatBytes(props.file.size_bytes));

const shaPrefix = computed(() =>
  props.file.sha256 !== null ? props.file.sha256.slice(0, 12) : null,
);

const hasTechDetails = computed(
  () => shaPrefix.value !== null || props.file.source_path !== null,
);
</script>

<template>
  <div class="preview-binary" data-testid="preview-binary">
    <div class="preview-binary__icon" aria-hidden="true">
      <FileIcon :size="28" :stroke-width="1.6" />
    </div>
    <h4 class="preview-binary__name">{{ props.file.filename }}</h4>
    <p class="preview-binary__notice">
      {{ props.notice ?? "暂不支持在线预览此格式，请下载后在本地查看。" }}
    </p>
    <dl class="preview-binary__meta">
      <div>
        <dt>类型</dt>
        <dd>{{ props.file.mime_type }}</dd>
      </div>
      <div>
        <dt>大小</dt>
        <dd class="preview-binary__num">{{ sizeText }}</dd>
      </div>
    </dl>
    <a
      class="primary-button preview-binary__download"
      :href="props.downloadUrl"
      :download="props.file.filename"
      data-testid="preview-binary-download"
    >
      <Download :size="15" :stroke-width="1.9" aria-hidden="true" />
      <span>下载文件</span>
    </a>
    <details v-if="hasTechDetails" class="preview-binary__tech">
      <summary>技术详情</summary>
      <dl class="preview-binary__tech-list">
        <div v-if="shaPrefix !== null">
          <dt>SHA-256</dt>
          <dd><code>{{ shaPrefix }}…</code></dd>
        </div>
        <div v-if="props.file.source_path !== null">
          <dt>来源路径</dt>
          <dd><code>{{ props.file.source_path }}</code></dd>
        </div>
      </dl>
    </details>
  </div>
</template>
