<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { AlertCircle, Download, Minus, Plus, RotateCw } from "@lucide/vue";

import type { FileSummary } from "@/types";

import { getPreviewUiState, patchPreviewUiState } from "./preview-cache";

const props = withDefaults(
  defineProps<{
    file: FileSummary;
    inlineUrl: string;
    downloadUrl?: string;
  }>(),
  {
    downloadUrl: "",
  },
);

const stageRef = ref<HTMLDivElement | null>(null);
const zoom = ref<number>(1);
const loading = ref(true);
const loadError = ref(false);
const retryNonce = ref(0);
const dimensions = ref<{ width: number; height: number } | null>(null);
const fittedBase = ref<{ width: number; height: number } | null>(null);
const isPanning = ref(false);

let activePointerId: number | null = null;
let panStartX = 0;
let panStartY = 0;
let panStartScrollLeft = 0;
let panStartScrollTop = 0;

const effectiveUrl = computed(() => {
  if (retryNonce.value === 0) {
    return props.inlineUrl;
  }
  const sep = props.inlineUrl.includes("?") ? "&" : "?";
  return `${props.inlineUrl}${sep}retry=${retryNonce.value}`;
});

const zoomPercent = computed(() => `${Math.round(zoom.value * 100)}%`);

const imageStyle = computed((): Record<string, string> | undefined => {
  if (zoom.value === 1) {
    return undefined;
  }
  if (fittedBase.value !== null) {
    return {
      width: `${Math.round(fittedBase.value.width * zoom.value)}px`,
      height: `${Math.round(fittedBase.value.height * zoom.value)}px`,
    };
  }
  return {
    transform: `scale(${zoom.value})`,
  };
});

watch(
  () => props.file.id,
  (fileId) => {
    zoom.value = getPreviewUiState(fileId).imageZoom ?? 1;
    loading.value = true;
    loadError.value = false;
    retryNonce.value = 0;
    dimensions.value = null;
    fittedBase.value = null;
    endPan();
  },
  { immediate: true },
);

watch(zoom, (next) => {
  patchPreviewUiState(props.file.id, { imageZoom: next });
  if (next <= 1) {
    endPan();
  }
});

function adjustZoom(delta: number): void {
  zoom.value = Math.max(
    0.5,
    Math.min(2.5, Number((zoom.value + delta).toFixed(2))),
  );
}

function resetZoom(): void {
  zoom.value = 1;
}

function computeFittedBase(img: HTMLImageElement): void {
  const natW = img.naturalWidth;
  const natH = img.naturalHeight;
  if (natW <= 0 || natH <= 0) {
    return;
  }
  const stage = stageRef.value;
  if (stage !== null && stage.clientWidth > 0 && stage.clientHeight > 0) {
    const availW = Math.max(120, stage.clientWidth - 24);
    const availH = Math.max(120, stage.clientHeight - 24);
    const scale = Math.min(1, availW / natW, availH / natH);
    fittedBase.value = {
      width: Math.max(1, Math.round(natW * scale)),
      height: Math.max(1, Math.round(natH * scale)),
    };
  } else {
    fittedBase.value = { width: natW, height: natH };
  }
}

function handleLoad(event: Event): void {
  loading.value = false;
  loadError.value = false;
  const img = event.target as HTMLImageElement | null;
  if (img !== null && img.naturalWidth > 0 && img.naturalHeight > 0) {
    dimensions.value = {
      width: img.naturalWidth,
      height: img.naturalHeight,
    };
    computeFittedBase(img);
  }
}

function handleError(): void {
  loading.value = false;
  loadError.value = true;
}

function retryLoad(): void {
  loadError.value = false;
  loading.value = true;
  retryNonce.value += 1;
}

function handleStagePointerDown(event: PointerEvent): void {
  if (zoom.value <= 1 || event.button !== 0) {
    return;
  }
  const stage = stageRef.value;
  if (stage === null) {
    return;
  }
  activePointerId = event.pointerId;
  isPanning.value = true;
  panStartX = event.clientX;
  panStartY = event.clientY;
  panStartScrollLeft = stage.scrollLeft;
  panStartScrollTop = stage.scrollTop;
  try {
    stage.setPointerCapture(event.pointerId);
  } catch {
    // Ignore unsupported pointer capture environments.
  }
}

function handleStagePointerMove(event: PointerEvent): void {
  if (!isPanning.value || event.pointerId !== activePointerId) {
    return;
  }
  const stage = stageRef.value;
  if (stage === null) {
    return;
  }
  const dx = event.clientX - panStartX;
  const dy = event.clientY - panStartY;
  stage.scrollLeft = panStartScrollLeft - dx;
  stage.scrollTop = panStartScrollTop - dy;
}

function endPan(event?: PointerEvent): void {
  if (
    event !== undefined &&
    activePointerId !== null &&
    event.pointerId !== activePointerId
  ) {
    return;
  }
  if (activePointerId !== null && stageRef.value !== null) {
    try {
      if (stageRef.value.hasPointerCapture(activePointerId)) {
        stageRef.value.releasePointerCapture(activePointerId);
      }
    } catch {
      // Ignore release errors.
    }
  }
  activePointerId = null;
  isPanning.value = false;
}

onBeforeUnmount(() => {
  endPan();
});
</script>

<template>
  <div class="preview-image" data-testid="preview-image">
    <div class="preview-toolbar">
      <div class="preview-toolbar__group">
        <button
          type="button"
          class="secondary-button preview-toolbar__btn"
          aria-label="缩小图片"
          :disabled="zoom <= 0.5"
          @click="adjustZoom(-0.25)"
        >
          <Minus :size="13" :stroke-width="2" aria-hidden="true" />
        </button>
        <span class="preview-image__zoom-pct" data-testid="preview-image-zoom">
          {{ zoomPercent }}
        </span>
        <button
          type="button"
          class="secondary-button preview-toolbar__btn"
          aria-label="放大图片"
          :disabled="zoom >= 2.5"
          @click="adjustZoom(0.25)"
        >
          <Plus :size="13" :stroke-width="2" aria-hidden="true" />
        </button>
        <button
          type="button"
          class="secondary-button preview-toolbar__btn"
          :aria-pressed="zoom === 1"
          @click="resetZoom"
        >
          适应窗口
        </button>
      </div>
      <span
        v-if="dimensions !== null"
        class="preview-image__dims"
        data-testid="preview-image-dims"
      >
        {{ dimensions.width }} × {{ dimensions.height }} px
      </span>
    </div>

    <div v-if="loadError" class="preview-error" role="alert">
      <AlertCircle :size="20" :stroke-width="1.9" aria-hidden="true" />
      <p>图片加载失败，可能是网络波动或格式不受浏览器支持。</p>
      <div class="preview-error__actions">
        <button type="button" class="secondary-button" @click="retryLoad">
          <RotateCw :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>重试</span>
        </button>
        <a
          v-if="props.downloadUrl"
          class="primary-button"
          :href="props.downloadUrl"
          :download="props.file.filename"
        >
          <Download :size="14" :stroke-width="1.8" aria-hidden="true" />
          <span>下载图片</span>
        </a>
      </div>
    </div>

    <div
      v-else
      ref="stageRef"
      class="preview-image__stage preview-image__stage--checker"
      :class="{
        'preview-image__stage--zoomed': zoom > 1,
        'preview-image__stage--panning': isPanning,
      }"
      @pointerdown="handleStagePointerDown"
      @pointermove="handleStagePointerMove"
      @pointerup="endPan"
      @pointercancel="endPan"
    >
      <div
        v-if="loading"
        class="mera-skeleton preview-image__skeleton"
        aria-hidden="true"
      ></div>
      <img
        :src="effectiveUrl"
        :alt="props.file.filename"
        class="preview-image__img"
        :style="imageStyle"
        draggable="false"
        loading="lazy"
        @load="handleLoad"
        @error="handleError"
      />
    </div>
  </div>
</template>
