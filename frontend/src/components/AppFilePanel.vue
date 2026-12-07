<script setup lang="ts">
import { ref } from "vue";
import { AlertCircle, Loader2, X } from "@lucide/vue";

import type { FileFilterKind } from "@/stores";
import type { FileSummary } from "@/types";

import AppConfirmDialog from "./AppConfirmDialog.vue";
import AppFileCard from "./AppFileCard.vue";
import AppFilePreview from "./AppFilePreview.vue";
import AppModal from "./AppModal.vue";

const props = withDefaults(
  defineProps<{
    files: readonly FileSummary[];
    filteredFiles: readonly FileSummary[];
    selectedFile: FileSummary | null;
    filterKind: FileFilterKind;
    loading: boolean;
    hasMore: boolean;
    loadingMore: boolean;
    error: string | null;
    onDeleteFile: (file: FileSummary) => Promise<void>;
  }>(),
  {},
);

const emit = defineEmits<{
  select: [file: FileSummary | null];
  close: [];
  filterChange: [kind: FileFilterKind];
  loadMore: [];
  retry: [];
}>();

const modalOpen = ref(false);
const pendingDelete = ref<FileSummary | null>(null);
const deleting = ref(false);

const filterTabs: readonly { kind: FileFilterKind; label: string }[] = [
  { kind: "all", label: "全部" },
  { kind: "artifact", label: "产物" },
  { kind: "upload", label: "上传" },
];

function requestDelete(file: FileSummary): void {
  pendingDelete.value = file;
}

function cancelDelete(): void {
  if (deleting.value) {
    return;
  }
  pendingDelete.value = null;
}

async function confirmDelete(): Promise<void> {
  const target = pendingDelete.value;
  if (target === null || deleting.value) {
    return;
  }
  deleting.value = true;
  try {
    await props.onDeleteFile(target);
    if (props.selectedFile?.id === target.id) {
      modalOpen.value = false;
    }
  } finally {
    deleting.value = false;
    pendingDelete.value = null;
  }
}

function handleBack(): void {
  modalOpen.value = false;
  emit("select", null);
}
</script>

<template>
  <div class="file-panel" data-testid="file-panel">
    <AppFilePreview
      v-if="props.selectedFile !== null && !modalOpen"
      :file="props.selectedFile"
      @back="handleBack"
      @close="emit('close')"
      @expand="modalOpen = true"
      @delete="requestDelete"
    />

    <section
      v-else-if="props.selectedFile === null"
      class="file-inspector-shell"
      aria-label="对话文件列表"
    >
      <header class="file-inspector-shell__header">
        <h3>文件与产物</h3>
        <button
          type="button"
          class="icon-button"
          aria-label="关闭文件侧栏"
          data-testid="files-inspector-close"
          @click="emit('close')"
        >
          <X :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </header>

      <div class="file-panel__tabs" role="tablist" aria-label="文件类型筛选">
        <button
          v-for="tab in filterTabs"
          :key="tab.kind"
          type="button"
          role="tab"
          class="file-panel__tab"
          :class="{ 'file-panel__tab--active': props.filterKind === tab.kind }"
          :aria-selected="props.filterKind === tab.kind"
          :data-testid="`file-filter-${tab.kind}`"
          @click="emit('filterChange', tab.kind)"
        >
          {{ tab.label }}
        </button>
      </div>

      <div class="file-inspector-shell__body">
        <div v-if="props.loading" class="preview-loading" role="status">
          <Loader2 class="file-card__spinner" :size="18" :stroke-width="2" aria-hidden="true" />
          <span>正在加载文件列表…</span>
        </div>

        <div v-else-if="props.error !== null" class="preview-error" role="alert">
          <AlertCircle :size="16" :stroke-width="1.9" aria-hidden="true" />
          <p>{{ props.error }}</p>
          <button type="button" class="secondary-button" @click="emit('retry')">
            重试
          </button>
        </div>

        <template v-else-if="props.filteredFiles.length > 0">
          <div class="file-inspector-shell__list">
            <AppFileCard
              v-for="item in props.filteredFiles"
              :key="item.id"
              :file="item"
              state="ready"
              compact
              show-delete
              @preview="emit('select', $event)"
              @delete="requestDelete"
            />
          </div>
          <button
            v-if="props.hasMore"
            type="button"
            class="secondary-button file-panel__load-more"
            :disabled="props.loadingMore"
            @click="emit('loadMore')"
          >
            {{ props.loadingMore ? "加载中…" : "加载更多文件" }}
          </button>
        </template>

        <p v-else class="file-inspector-shell__empty">
          {{
            props.files.length === 0
              ? "当前对话还没有文件。上传附件或让麦芽生成文档后，将在此处展示。"
              : "该分类下暂无文件。"
          }}
        </p>
      </div>
    </section>

    <AppModal
      v-if="props.selectedFile !== null"
      :open="modalOpen"
      title-id="file-preview-modal-title"
      test-id="file-preview-modal"
      @close="modalOpen = false"
    >
      <div class="file-preview-modal-frame">
        <span id="file-preview-modal-title" class="visually-hidden">
          {{ props.selectedFile.filename }}
        </span>
        <AppFilePreview
          :file="props.selectedFile"
          in-modal
          @close="modalOpen = false"
          @delete="requestDelete"
        />
      </div>
    </AppModal>

    <AppConfirmDialog
      :open="pendingDelete !== null"
      title="删除这个文件？"
      confirm-label="确认删除"
      loading-label="正在删除…"
      :loading="deleting"
      danger
      test-id="delete-file-confirm-dialog"
      confirm-test-id="confirm-delete-file"
      @cancel="cancelDelete"
      @confirm="confirmDelete"
    >
      将永久删除「<strong>{{ pendingDelete?.filename }}</strong>」，删除后无法恢复。
    </AppConfirmDialog>
  </div>
</template>
