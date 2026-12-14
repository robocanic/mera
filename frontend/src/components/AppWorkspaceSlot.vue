<script setup lang="ts">
import { computed } from "vue";
import { Pin, PinOff, X } from "@lucide/vue";

import { useFileStore, useWorkspaceSlotStore } from "@/stores";
import type { EntityId, FileSummary } from "@/types";

import AppFileSlotPanel from "./AppFileSlotPanel.vue";
import AppOverviewBody from "./AppOverviewBody.vue";
import {
  getSlotRenderer,
  registerSlotRenderer,
  resolveSlotDetailTitle,
} from "./slot-registry";

if (getSlotRenderer("file") === null) {
  registerSlotRenderer({
    kind: "file",
    component: AppFileSlotPanel,
    resolveTitle: (id) =>
      useFileStore().getFileById(id)?.filename ?? "文件预览",
  });
}

const props = withDefaults(
  defineProps<{
    conversationId?: EntityId | null;
    storageEnabled?: boolean;
  }>(),
  {
    conversationId: null,
    storageEnabled: true,
  },
);

const emit = defineEmits<{
  selectFile: [file: FileSummary];
  requestDeleteFile: [file: FileSummary];
  loadMoreFiles: [];
  retryFiles: [];
  locateFile: [file: FileSummary];
}>();

const fileStore = useFileStore();
const slotStore = useWorkspaceSlotStore();

const isOverviewView = computed(
  () => slotStore.activeItem?.kind === "overview",
);

const activeDetailItem = computed(() =>
  slotStore.activeItem !== null && slotStore.activeItem.kind !== "overview"
    ? slotStore.activeItem
    : null,
);

const activeRenderer = computed(() =>
  activeDetailItem.value !== null
    ? getSlotRenderer(activeDetailItem.value.kind)
    : null,
);

const detailTabLabel = computed(() => {
  const detail = slotStore.lastDetailItem;
  if (detail === null) {
    return "";
  }
  return resolveSlotDetailTitle(detail);
});

const overviewFiles = computed(() =>
  fileStore.filesForConversation(props.conversationId),
);
const overviewFilteredFiles = computed(() =>
  fileStore.filteredFilesForConversation(props.conversationId),
);
const overviewCounts = computed(() =>
  fileStore.countsForConversation(props.conversationId),
);
const overviewLoading = computed(() =>
  fileStore.isLoadingForConversation(props.conversationId),
);
const overviewHasMore = computed(() =>
  fileStore.hasMoreForConversation(props.conversationId),
);
const overviewLoadingMore = computed(() =>
  fileStore.isLoadingMoreForConversation(props.conversationId),
);
const overviewError = computed(() =>
  fileStore.errorForConversation(props.conversationId),
);
</script>

<template>
  <div class="workspace-slot file-panel" data-testid="file-panel">
    <div
      v-if="slotStore.showDockBar"
      class="workspace-slot__dock-bar"
      role="tablist"
      aria-label="右侧槽位切换"
      data-testid="workspace-slot-dock-bar"
    >
      <button
        type="button"
        role="tab"
        class="workspace-slot__dock-tab"
        :class="{ 'workspace-slot__dock-tab--active': isOverviewView }"
        :aria-selected="isOverviewView"
        data-testid="slot-dock-overview"
        @click="slotStore.focusDockedOverview()"
      >
        <Pin :size="12" :stroke-width="2" aria-hidden="true" />
        <span class="workspace-slot__dock-label">总览</span>
      </button>
      <button
        type="button"
        role="tab"
        class="workspace-slot__dock-tab"
        :class="{ 'workspace-slot__dock-tab--active': !isOverviewView }"
        :aria-selected="!isOverviewView"
        :title="detailTabLabel"
        data-testid="slot-dock-detail"
        @click="slotStore.focusLastDetail()"
      >
        <span class="workspace-slot__dock-label">{{ detailTabLabel }}</span>
      </button>
    </div>

    <section
      v-if="isOverviewView"
      class="file-inspector-shell"
      aria-label="已钉住的对话总览"
      data-testid="docked-overview-panel"
    >
      <header class="file-inspector-shell__header">
        <div class="workspace-slot__header-title">
          <h3>总览</h3>
        </div>
        <div class="workspace-slot__header-actions">
          <button
            type="button"
            class="icon-button workspace-slot__pin-active"
            aria-label="取消钉住总览"
            title="取消钉住（恢复为顶栏浮层）"
            data-testid="overview-unpin"
            @click="slotStore.setOverviewPinned(false)"
          >
            <PinOff :size="15" :stroke-width="1.8" aria-hidden="true" />
          </button>
          <button
            type="button"
            class="icon-button"
            aria-label="关闭右侧工作台"
            title="关闭右侧工作台"
            data-testid="files-inspector-close"
            @click="slotStore.closeSlot()"
          >
            <X :size="16" :stroke-width="1.8" aria-hidden="true" />
          </button>
        </div>
      </header>
      <div class="file-inspector-shell__body">
        <AppOverviewBody
          v-if="props.storageEnabled"
          :files="overviewFiles"
          :filtered-files="overviewFilteredFiles"
          :counts="overviewCounts"
          :filter-kind="fileStore.filterKind"
          :active-file-id="slotStore.activeFileId"
          :loading="overviewLoading"
          :has-more="overviewHasMore"
          :loading-more="overviewLoadingMore"
          :error="overviewError"
          @select-file="emit('selectFile', $event)"
          @delete-file="emit('requestDeleteFile', $event)"
          @filter-change="fileStore.setFilterKind($event)"
          @load-more="emit('loadMoreFiles')"
          @retry="emit('retryFiles')"
        />
      </div>
    </section>

    <component
      :is="activeRenderer.component"
      v-else-if="activeDetailItem !== null && activeRenderer !== null"
      :item-id="activeDetailItem.id"
      :conversation-id="props.conversationId"
      :on-request-delete-file="(file: FileSummary) => emit('requestDeleteFile', file)"
      :on-locate-file="(file: FileSummary) => emit('locateFile', file)"
    />
  </div>
</template>
