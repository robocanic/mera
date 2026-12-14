<script setup lang="ts">
import { computed, ref, useSlots } from "vue";
import { AlertCircle } from "@lucide/vue";

import type { FileFilterCounts, FileFilterKind } from "@/stores";
import type { EntityId, FileSummary } from "@/types";

import AppFileCard from "./AppFileCard.vue";

const props = withDefaults(
  defineProps<{
    files: readonly FileSummary[];
    filteredFiles: readonly FileSummary[];
    counts: FileFilterCounts;
    filterKind: FileFilterKind;
    activeFileId?: EntityId | null;
    loading: boolean;
    hasMore: boolean;
    loadingMore: boolean;
    error: string | null;
  }>(),
  {
    activeFileId: null,
  },
);

const emit = defineEmits<{
  selectFile: [file: FileSummary];
  deleteFile: [file: FileSummary];
  filterChange: [kind: FileFilterKind];
  loadMore: [];
  retry: [];
}>();

defineSlots<{
  sections?: () => unknown;
}>();

const slots = useSlots();
const hasExtraSections = computed(() => Boolean(slots.sections));

const tabRefs = ref<HTMLButtonElement[]>([]);

const filterTabs: readonly { kind: FileFilterKind; label: string }[] = [
  { kind: "all", label: "全部" },
  { kind: "artifact", label: "产物" },
  { kind: "upload", label: "上传" },
];

const showFilterTabs = computed(
  () =>
    props.counts.all > 3 ||
    (props.counts.artifact > 0 && props.counts.upload > 0) ||
    props.filterKind !== "all",
);

function countForKind(kind: FileFilterKind): number {
  return props.counts[kind];
}

function handleTabKeydown(event: KeyboardEvent, index: number): void {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
    return;
  }
  event.preventDefault();
  const delta = event.key === "ArrowRight" ? 1 : -1;
  const nextIndex = (index + delta + filterTabs.length) % filterTabs.length;
  const nextTab = filterTabs[nextIndex];
  if (nextTab !== undefined) {
    emit("filterChange", nextTab.kind);
    tabRefs.value[nextIndex]?.focus();
  }
}
</script>

<template>
  <div class="overview-body" data-testid="overview-body">
    <slot name="sections" />

    <section class="overview-section" aria-label="文件">
      <div v-if="hasExtraSections" class="overview-section__head">
        <span class="overview-section__title">
          文件
          <span v-if="props.counts.all > 0" class="overview-section__count">{{ props.counts.all }}</span>
        </span>
      </div>

      <div
        v-if="showFilterTabs"
        class="file-panel__tabs"
        role="tablist"
        aria-label="文件类型筛选"
      >
        <button
          v-for="(tab, idx) in filterTabs"
          :key="tab.kind"
          ref="tabRefs"
          type="button"
          role="tab"
          :id="`overview-file-tab-${tab.kind}`"
          class="file-panel__tab"
          :class="{ 'file-panel__tab--active': props.filterKind === tab.kind }"
          :aria-selected="props.filterKind === tab.kind"
          :tabindex="props.filterKind === tab.kind ? 0 : -1"
          aria-controls="overview-file-tabpanel"
          :data-testid="`file-filter-${tab.kind}`"
          @click="emit('filterChange', tab.kind)"
          @keydown="handleTabKeydown($event, idx)"
        >
          <span>{{ tab.label }}</span>
          <span v-if="countForKind(tab.kind) > 0" class="file-panel__tab-count">
            {{ countForKind(tab.kind) }}
          </span>
        </button>
      </div>

      <div
        id="overview-file-tabpanel"
        :role="showFilterTabs ? 'tabpanel' : undefined"
        :aria-labelledby="showFilterTabs ? `overview-file-tab-${props.filterKind}` : undefined"
        class="overview-section__panel"
      >
        <div
          v-if="props.loading"
          class="overview-skeleton-list"
          role="status"
          aria-label="正在加载文件列表"
        >
          <span class="visually-hidden">正在加载文件列表…</span>
          <div v-for="row in 3" :key="row" class="overview-skeleton-row">
            <span class="mera-skeleton overview-skeleton-row__icon"></span>
            <span class="mera-skeleton mera-skeleton--line" style="width: 68%"></span>
          </div>
        </div>

        <div v-else-if="props.error !== null" class="preview-error" role="alert">
          <AlertCircle :size="15" :stroke-width="1.8" aria-hidden="true" />
          <p>{{ props.error }}</p>
          <button type="button" class="secondary-button" @click="emit('retry')">
            重试
          </button>
        </div>

        <template v-else-if="props.filteredFiles.length > 0">
          <div class="overview-file-list">
            <AppFileCard
              v-for="item in props.filteredFiles"
              :key="item.id"
              :file="item"
              state="ready"
              variant="row"
              show-delete
              :active="props.activeFileId === item.id"
              @preview="emit('selectFile', $event)"
              @delete="emit('deleteFile', $event)"
            />
          </div>
          <button
            v-if="props.hasMore"
            type="button"
            class="secondary-button file-panel__load-more"
            :disabled="props.loadingMore"
            @click="emit('loadMore')"
          >
            {{ props.loadingMore ? "加载中…" : "加载更多" }}
          </button>
        </template>

        <div v-else class="overview-empty">
          <p class="overview-empty__text">
            {{ props.files.length === 0 ? "暂无文件" : "该分类下暂无文件" }}
          </p>
        </div>
      </div>
    </section>
  </div>
</template>
