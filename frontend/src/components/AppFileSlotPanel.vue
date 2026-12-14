<script setup lang="ts">
import { computed, onUpdated, ref, watch } from "vue";

import { useFileStore, useWorkspaceSlotStore } from "@/stores";
import type { EntityId, FileSummary } from "@/types";

import AppFilePreview from "./AppFilePreview.vue";
import AppModal from "./AppModal.vue";

const props = defineProps<{
  itemId: EntityId;
  conversationId: EntityId | null;
  onRequestDeleteFile?: (file: FileSummary) => void;
  onLocateFile?: (file: FileSummary) => void;
}>();

const fileStore = useFileStore();
const slotStore = useWorkspaceSlotStore();
const isClient = typeof document !== "undefined";
const fullscreenHostRef = ref<HTMLDivElement | null>(null);
const modalRef = ref<{ focusContent: () => void } | null>(null);
const previewRef = ref<{ focusReturnTarget: () => void } | null>(null);

const files = computed<readonly FileSummary[]>(() =>
  fileStore.filesForConversation(props.conversationId),
);

const activeFile = computed<FileSummary | null>(() =>
  fileStore.getFileById(props.itemId),
);

const fullscreenOpen = computed(
  () =>
    slotStore.fullscreenFileId !== null &&
    activeFile.value !== null &&
    slotStore.fullscreenFileId === activeFile.value.id,
);

let pendingModalFocus = false;
let pendingReturnFocus = false;

watch(fullscreenOpen, (isOpen, wasOpen) => {
  if (isOpen) {
    pendingModalFocus = true;
    pendingReturnFocus = false;
  } else if (wasOpen) {
    pendingModalFocus = false;
    pendingReturnFocus = true;
  }
});

const teleportActive = computed(
  () => isClient && fullscreenOpen.value && fullscreenHostRef.value !== null,
);

onUpdated(() => {
  if (pendingModalFocus && fullscreenOpen.value && teleportActive.value) {
    pendingModalFocus = false;
    modalRef.value?.focusContent();
    return;
  }
  if (pendingReturnFocus && !fullscreenOpen.value && !teleportActive.value) {
    pendingReturnFocus = false;
    if (
      typeof document !== "undefined" &&
      (document.activeElement === null ||
        document.activeElement === document.body)
    ) {
      previewRef.value?.focusReturnTarget();
    }
  }
});

function handlePreviewBack(): void {
  if (slotStore.canGoBack) {
    slotStore.goBack();
    return;
  }
  slotStore.focusDockedOverview();
}

function handleStepFile(file: FileSummary): void {
  fileStore.rememberSnapshot(file);
  slotStore.openFile(file.id);
}
</script>

<template>
  <template v-if="activeFile !== null">
    <div
      v-if="fullscreenOpen"
      class="workspace-slot__fullscreen-placeholder"
      role="status"
    >
      <span>已在全屏画布中打开「{{ activeFile.filename }}」</span>
      <button
        type="button"
        class="secondary-button"
        @click="slotStore.closeFullscreenFile()"
      >
        返回侧栏预览
      </button>
    </div>

    <Teleport
      :to="fullscreenHostRef ?? 'body'"
      :disabled="!teleportActive"
    >
      <AppFilePreview
        ref="previewRef"
        :file="activeFile"
        :files="files"
        :active="slotStore.slotOpen"
        :in-modal="teleportActive"
        :show-back="slotStore.canGoBack || slotStore.overviewPinned"
        @back="handlePreviewBack"
        @close="
          fullscreenOpen
            ? slotStore.closeFullscreenFile()
            : slotStore.closeSlot()
        "
        @expand="slotStore.openFullscreenFile(activeFile.id)"
        @delete="props.onRequestDeleteFile?.($event)"
        @step-file="handleStepFile"
        @locate="props.onLocateFile?.($event)"
      />
    </Teleport>

    <AppModal
      ref="modalRef"
      :open="fullscreenOpen"
      size="xl"
      flush
      no-transition
      title-id="file-preview-modal-title"
      test-id="file-preview-modal"
      @close="slotStore.closeFullscreenFile()"
    >
      <div ref="fullscreenHostRef" class="file-preview-modal-frame">
        <span id="file-preview-modal-title" class="visually-hidden">
          {{ activeFile.filename }}
        </span>
      </div>
    </AppModal>
  </template>
</template>
