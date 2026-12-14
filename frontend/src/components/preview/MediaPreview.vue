<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { AlertCircle, Download, RotateCw } from "@lucide/vue";

import type { EntityId, FileSummary } from "@/types";
import { formatBytes } from "@/utils/format";

import { getPreviewUiState, patchPreviewUiState } from "./preview-cache";
import { isAudioFile } from "./resolve-preview";

const props = withDefaults(
  defineProps<{
    file: FileSummary;
    inlineUrl: string;
    downloadUrl?: string;
    active?: boolean;
  }>(),
  {
    downloadUrl: "",
    active: true,
  },
);

const mediaEl = ref<HTMLMediaElement | null>(null);
const loadError = ref(false);
const retryNonce = ref(0);

const audioOnly = computed(() =>
  isAudioFile(props.file.mime_type, props.file.filename),
);

const effectiveUrl = computed(() => {
  if (retryNonce.value === 0) {
    return props.inlineUrl;
  }
  const sep = props.inlineUrl.includes("?") ? "&" : "?";
  return `${props.inlineUrl}${sep}retry=${retryNonce.value}`;
});

function saveCurrentTime(fileId: string): void {
  const el = mediaEl.value;
  if (el !== null && Number.isFinite(el.currentTime) && el.currentTime > 0) {
    patchPreviewUiState(fileId, { mediaCurrentTime: el.currentTime });
  }
}

function handleLoadedMetadata(): void {
  const el = mediaEl.value;
  if (el === null) {
    return;
  }
  const saved = getPreviewUiState(props.file.id).mediaCurrentTime;
  if (
    typeof saved === "number" &&
    Number.isFinite(saved) &&
    saved > 0 &&
    (!Number.isFinite(el.duration) || saved < el.duration)
  ) {
    el.currentTime = saved;
  }
}

function handleTimeUpdate(): void {
  saveCurrentTime(props.file.id);
}

function pauseMedia(saveForFileId?: EntityId | null): void {
  const el = mediaEl.value;
  if (el !== null) {
    if (saveForFileId !== null) {
      saveCurrentTime(saveForFileId ?? props.file.id);
    }
    if (!el.paused) {
      el.pause();
    }
  }
}

watch(
  () => props.active,
  (isActive) => {
    if (!isActive) {
      pauseMedia();
    }
  },
);

watch(
  () => props.file.id,
  (_nextId, prevId) => {
    pauseMedia(prevId ?? null);
    loadError.value = false;
    retryNonce.value = 0;
  },
);

onBeforeUnmount(() => {
  pauseMedia();
});

function handleMediaError(): void {
  loadError.value = true;
}

function retryLoad(): void {
  loadError.value = false;
  retryNonce.value += 1;
}
</script>

<template>
  <div class="preview-media" data-testid="preview-media">
    <div v-if="loadError" class="preview-error preview-media__fallback" role="alert">
      <AlertCircle :size="22" :stroke-width="1.8" aria-hidden="true" />
      <p>
        当前浏览器不支持该{{ audioOnly ? "音频" : "视频" }}编码（例如部分手机 HEVC .mov/.mkv 文件），或流式加载失败。
      </p>
      <p class="preview-media__fallback-meta">
        文件已完整保存（{{ formatBytes(props.file.size_bytes) }}），可下载到本地播放器查看。
      </p>
      <div class="preview-error__actions">
        <button type="button" class="secondary-button" @click="retryLoad">
          <RotateCw :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>重试播放</span>
        </button>
        <a
          v-if="props.downloadUrl"
          class="primary-button"
          :href="props.downloadUrl"
          :download="props.file.filename"
        >
          <Download :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>下载原文件</span>
        </a>
      </div>
    </div>

    <audio
      v-else-if="audioOnly"
      ref="mediaEl"
      controls
      preload="metadata"
      class="preview-media__audio"
      :src="effectiveUrl"
      :aria-label="`播放音频 ${props.file.filename}`"
      @loadedmetadata="handleLoadedMetadata"
      @timeupdate="handleTimeUpdate"
      @pause="handleTimeUpdate"
      @error="handleMediaError"
    />
    <video
      v-else
      ref="mediaEl"
      controls
      playsinline
      preload="metadata"
      class="preview-media__video"
      :src="effectiveUrl"
      :aria-label="`播放视频 ${props.file.filename}`"
      @loadedmetadata="handleLoadedMetadata"
      @timeupdate="handleTimeUpdate"
      @pause="handleTimeUpdate"
      @error="handleMediaError"
    />
  </div>
</template>
