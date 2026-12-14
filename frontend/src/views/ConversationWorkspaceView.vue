<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Layers, PanelRight } from "@lucide/vue";

import {
  AppBrandMark,
  AppChatComposer,
  AppConfirmDialog,
  AppConversationSidebar,
  AppMessageList,
  AppOverviewBody,
  AppOverviewPopover,
  AppShell,
  AppShortcutsDialog,
  AppStatusBanner,
  AppWorkspaceSlot,
} from "@/components";
import { useWorkspaceShortcuts } from "@/composables";
import { notifyError, notifyToast } from "@/errors";
import { useSessionStore, useWorkspaceSlotStore } from "@/stores";
import type { FileSummary } from "@/types";
import { formatModShortcut } from "@/utils/platform";

import { useConversationWorkspace } from "./useConversationWorkspace";

type PendingNavigationAction =
  | Readonly<{ kind: "select"; conversationId: string }>
  | Readonly<{ kind: "create" }>
  | Readonly<{ kind: "route"; fullPath: string }>;

const route = useRoute();
const router = useRouter();
const workspace = useConversationWorkspace();
const session = useSessionStore();
const slotStore = useWorkspaceSlotStore();
const mobileOpen = ref(false);
const sidebarCollapsed = ref(false);
const shortcutsOpen = ref(false);
const pendingDeleteId = ref<string | null>(null);
const deletingConversation = ref(false);
const pendingPopoverDeleteFile = ref<FileSummary | null>(null);
const deletingPopoverFile = ref(false);
const pendingNavigation = ref<PendingNavigationAction | null>(null);
const composerRef = ref<InstanceType<typeof AppChatComposer> | null>(null);
const messageListRef = ref<InstanceType<typeof AppMessageList> | null>(null);
const overviewShortcutHint = formatModShortcut(".");
let allowConfirmedNavigation = false;

const inspectorOpenModel = computed({
  get: () => workspace.inspectorOpen.value,
  set: (next: boolean) => workspace.toggleFileInspector(next),
});

const title = computed(() => {
  if (workspace.conversationNotFound.value) {
    return "对话不存在";
  }
  return workspace.current.value?.title ?? "新对话";
});
const agentStatusLabels = {
  idle: "空闲",
  running: "回复中",
  failed: "需处理",
} as const;

const showHeaderStatus = computed(() => {
  const status = workspace.current.value?.agent_status;
  return status === "running" || status === "failed";
});

const visibleBanner = computed(() => workspace.status.value);

const isEmptyStage = computed(
  () =>
    !workspace.conversationNotFound.value &&
    !workspace.loadingTurns.value &&
    workspace.turns.value.length === 0 &&
    workspace.streamingMessages.value.length === 0 &&
    workspace.tools.value.length === 0,
);

const overviewBadgeText = computed(() => {
  const count = workspace.files.value.length;
  if (count === 0) {
    return null;
  }
  return workspace.hasMoreFiles.value ? `${count}+` : String(count);
});

const overviewAriaLabel = computed(() => {
  if (workspace.overviewPinned.value) {
    return workspace.inspectorOpen.value ? "收起已钉住的总览" : "展开已钉住的总览";
  }
  return workspace.overviewPopoverOpen.value ? "收起本对话总览" : "打开本对话总览";
});

const pendingDeleteConversation = computed(() => {
  if (pendingDeleteId.value === null) {
    return null;
  }
  return (
    workspace.conversations.value.find(
      (item) => item.id === pendingDeleteId.value,
    ) ?? null
  );
});

async function initialize(): Promise<void> {
  await workspace.initialize();
}

async function performSelectConversation(conversationId: string): Promise<void> {
  mobileOpen.value = false;
  allowConfirmedNavigation = true;
  try {
    composerRef.value?.cancelPendingUploads();
    await workspace.navigateToConversation(conversationId);
  } finally {
    allowConfirmedNavigation = false;
  }
}

async function performCreateConversation(): Promise<void> {
  mobileOpen.value = false;
  allowConfirmedNavigation = true;
  try {
    composerRef.value?.cancelPendingUploads();
    await workspace.createConversation();
    await nextTick();
    composerRef.value?.focus();
  } finally {
    allowConfirmedNavigation = false;
  }
}

async function selectConversation(conversationId: string): Promise<void> {
  if (
    conversationId !== workspace.current.value?.id &&
    composerRef.value?.hasPendingAttachments()
  ) {
    pendingNavigation.value = { kind: "select", conversationId };
    return;
  }
  await performSelectConversation(conversationId);
}

async function handleCreateConversation(): Promise<void> {
  if (composerRef.value?.hasPendingAttachments()) {
    pendingNavigation.value = { kind: "create" };
    return;
  }
  await performCreateConversation();
}

function cancelPendingNavigation(): void {
  pendingNavigation.value = null;
}

async function confirmPendingNavigation(): Promise<void> {
  const action = pendingNavigation.value;
  pendingNavigation.value = null;
  if (action === null) {
    return;
  }
  if (action.kind === "create") {
    await performCreateConversation();
  } else if (action.kind === "route") {
    allowConfirmedNavigation = true;
    try {
      composerRef.value?.cancelPendingUploads();
      await router.push(action.fullPath);
    } finally {
      allowConfirmedNavigation = false;
    }
  } else {
    await performSelectConversation(action.conversationId);
  }
}

function handleQuickPrompt(prompt: string): void {
  if (!workspace.inputEnabled.value || workspace.submitting.value) {
    return;
  }
  composerRef.value?.setDraft(prompt, { focus: true });
}

function handleDropFiles(files: File[]): void {
  composerRef.value?.addFiles(files);
}

const showOverview = computed(
  () =>
    workspace.hasWorkbenchCapabilities.value &&
    workspace.current.value !== null &&
    !workspace.conversationNotFound.value,
);

function handleLocateFile(file: FileSummary): void {
  slotStore.closeFullscreenFile();
  if (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(max-width: 1024px)").matches
  ) {
    slotStore.closeSlot();
  }
  void nextTick(() => {
    const found = messageListRef.value?.locateFileCard(file.id) ?? false;
    if (!found) {
      notifyToast("该文件对应的消息尚未加载在当前视图中。", "info");
    }
  });
}

function requestPopoverDeleteFile(file: FileSummary): void {
  pendingPopoverDeleteFile.value = file;
}

function cancelPopoverDeleteFile(): void {
  if (deletingPopoverFile.value) {
    return;
  }
  pendingPopoverDeleteFile.value = null;
}

async function handleDeleteFile(file: FileSummary): Promise<void> {
  const deleted = await workspace.deleteFile(file);
  if (deleted) {
    composerRef.value?.removeUploadedFile(file.id);
  }
}

async function confirmPopoverDeleteFile(): Promise<void> {
  const target = pendingPopoverDeleteFile.value;
  if (target === null || deletingPopoverFile.value) {
    return;
  }
  deletingPopoverFile.value = true;
  try {
    await handleDeleteFile(target);
  } catch {
    // Error toast is emitted by useWorkspaceFiles.deleteFile.
  } finally {
    deletingPopoverFile.value = false;
    pendingPopoverDeleteFile.value = null;
  }
}

function requestRemoveConversation(conversationId: string): void {
  pendingDeleteId.value = conversationId;
}

function cancelRemoveConversation(): void {
  if (deletingConversation.value) {
    return;
  }
  pendingDeleteId.value = null;
}

async function confirmRemoveConversation(): Promise<void> {
  const id = pendingDeleteId.value;
  if (id === null || deletingConversation.value) {
    return;
  }
  deletingConversation.value = true;
  try {
    await workspace.removeConversation(id);
  } finally {
    deletingConversation.value = false;
    pendingDeleteId.value = null;
  }
}

async function logout(): Promise<void> {
  if (session.loading) {
    return;
  }
  try {
    await session.logout();
  } catch (error: unknown) {
    notifyError(error, "logout");
  }
}

useWorkspaceShortcuts({
  onNewConversation: () => {
    void handleCreateConversation();
  },
  onToggleSidebar: () => {
    sidebarCollapsed.value = !sidebarCollapsed.value;
  },
  onFocusComposer: () => {
    composerRef.value?.focus();
  },
  onToggleOverview: () => {
    if (showOverview.value) {
      workspace.toggleOverviewPopover();
    }
  },
  onEscape: () => {
    if (shortcutsOpen.value) {
      shortcutsOpen.value = false;
      return;
    }
    if (pendingNavigation.value !== null) {
      cancelPendingNavigation();
      return;
    }
    if (pendingPopoverDeleteFile.value !== null) {
      cancelPopoverDeleteFile();
      return;
    }
    if (pendingDeleteId.value !== null) {
      cancelRemoveConversation();
      return;
    }
    if (workspace.overviewPopoverOpen.value) {
      workspace.closeOverviewPopover();
    }
  },
});

let removeRouterGuard: (() => void) | null = null;

function guardRouteNavigation(targetFullPath: string, targetConversationId: unknown): boolean {
  if (allowConfirmedNavigation) {
    return true;
  }
  const nextId = typeof targetConversationId === "string" ? targetConversationId : null;
  const currentId = workspace.current.value?.id ?? null;
  if (nextId === currentId) {
    return true;
  }
  if (composerRef.value?.hasPendingAttachments()) {
    pendingNavigation.value = { kind: "route", fullPath: targetFullPath };
    return false;
  }
  return true;
}

function handleBeforeUnload(event: BeforeUnloadEvent): void {
  if (composerRef.value?.hasActiveUploads()) {
    event.preventDefault();
    event.returnValue = "";
  }
}

watch(
  () => route.params.conversationId,
  (next, previous) => {
    const nextId = typeof next === "string" ? next : null;
    const previousId = typeof previous === "string" ? previous : null;
    if (nextId !== null && nextId !== previousId) {
      if (nextId !== workspace.current.value?.id) {
        composerRef.value?.cancelPendingUploads();
      }
      void workspace.openConversation(nextId);
    } else if (nextId === null && previousId !== null) {
      composerRef.value?.cancelPendingUploads();
      workspace.enterDraft();
    }
  },
);

onMounted(() => {
  if (typeof window !== "undefined") {
    window.addEventListener("beforeunload", handleBeforeUnload);
  }
  removeRouterGuard = router.beforeEach((to) =>
    guardRouteNavigation(to.fullPath, to.params.conversationId),
  );
  void initialize();
});

onBeforeUnmount(() => {
  if (typeof window !== "undefined") {
    window.removeEventListener("beforeunload", handleBeforeUnload);
  }
  removeRouterGuard?.();
  removeRouterGuard = null;
  workspace.disconnect();
});
</script>

<template>
  <AppShell
    v-model:mobile-open="mobileOpen"
    v-model:sidebar-collapsed="sidebarCollapsed"
    v-model:inspector-open="inspectorOpenModel"
    :inspector-width="workspace.slotWidth.value"
    :drop-enabled="workspace.storageEnabled.value && workspace.inputEnabled.value"
    :display-name="session.user?.display_name ?? null"
    :logout-loading="session.loading"
    :empty-stage="isEmptyStage"
    @logout="logout"
    @create="handleCreateConversation"
    @open-shortcuts="shortcutsOpen = true"
    @resize-inspector="workspace.setSlotWidth"
    @drop-files="handleDropFiles"
  >
    <template #sidebar>
      <AppConversationSidebar
        :conversations="workspace.conversations.value"
        :current-id="workspace.current.value?.id ?? null"
        :loading="workspace.loadingConversations.value"
        :has-more="workspace.hasMoreConversations.value"
        @create="handleCreateConversation"
        @select="selectConversation"
        @rename="workspace.renameConversation"
        @remove="requestRemoveConversation"
        @load-more="workspace.loadMore"
      />
    </template>
    <template #header>
      <div class="workspace-header">
        <div class="workspace-header__title-group">
          <h2>{{ title }}</h2>
          <span
            v-if="showHeaderStatus && workspace.current.value"
            class="workspace-header__status"
            :class="`workspace-header__status--${workspace.current.value.agent_status}`"
          >
            <span class="workspace-header__status-dot" aria-hidden="true"></span>
            <span>{{ agentStatusLabels[workspace.current.value.agent_status] }}</span>
          </span>
        </div>

        <div
          v-if="showOverview || workspace.hasSlotQuickToggle.value"
          class="workspace-header__right"
        >
          <button
            v-if="showOverview"
            type="button"
            class="workspace-header__overview-pill"
            :class="{
              'workspace-header__overview-pill--open': workspace.overviewPopoverOpen.value,
              'workspace-header__overview-pill--pinned': workspace.overviewPinned.value,
            }"
            data-overview-trigger="true"
            aria-haspopup="dialog"
            :aria-expanded="
              workspace.overviewPopoverOpen.value ||
              (workspace.overviewPinned.value && workspace.inspectorOpen.value)
            "
            :aria-label="overviewAriaLabel"
            :title="`总览 (${overviewShortcutHint})`"
            data-testid="overview-trigger"
            @click="workspace.toggleOverviewPopover()"
          >
            <Layers :size="16" :stroke-width="1.75" aria-hidden="true" />
            <span
              v-if="overviewBadgeText !== null"
              class="workspace-header__files-badge"
              data-testid="overview-file-count"
            >
              {{ overviewBadgeText }}
            </span>
          </button>

          <button
            v-if="workspace.hasSlotQuickToggle.value"
            type="button"
            class="icon-button workspace-header__files-toggle"
            :class="{ 'workspace-header__files-toggle--active': workspace.inspectorOpen.value }"
            :aria-expanded="workspace.inspectorOpen.value"
            :aria-label="workspace.inspectorOpen.value ? '收起右侧工作台' : '展开右侧工作台'"
            :title="workspace.inspectorOpen.value ? '收起右侧工作台' : '展开右侧工作台'"
            data-testid="files-inspector-toggle"
            @click="workspace.toggleFileInspector()"
          >
            <PanelRight :size="16" :stroke-width="1.8" aria-hidden="true" />
          </button>
        </div>
      </div>
    </template>
    <template #banner>
      <Transition name="mera-banner">
        <AppStatusBanner
          v-if="visibleBanner"
          :kind="visibleBanner.kind"
          :message="visibleBanner.message"
          :action-label="visibleBanner.actionLabel"
          @action="workspace.recoverStream"
        />
      </Transition>
    </template>

    <section
      v-if="workspace.conversationNotFound.value"
      class="conversation-not-found"
      aria-labelledby="conversation-not-found-heading"
      data-testid="conversation-not-found"
    >
      <div class="conversation-not-found__card">
        <AppBrandMark size="md" mood="error" />
        <h2 id="conversation-not-found-heading">该对话不存在或已被删除</h2>
        <p class="conversation-not-found__desc">
          你可能访问了已删除的对话或无效链接，可以随时开启一段新的经营对话。
        </p>
        <button
          type="button"
          class="primary-button"
          data-testid="conversation-not-found-new"
          @click="handleCreateConversation"
        >
          开始新对话
        </button>
      </div>
    </section>
    <AppMessageList
      v-else
      ref="messageListRef"
      :turns="workspace.turns.value"
      :active-turn-id="workspace.activeTurnId.value"
      :active-file-id="workspace.activeFileId.value"
      :streaming-messages="workspace.streamingMessages.value"
      :tools="workspace.tools.value"
      :display-name="session.user?.display_name ?? null"
      :loading="workspace.loadingTurns.value"
      :has-more="workspace.hasMoreTurns.value"
      :loading-older="workspace.loadingOlderTurns.value"
      :messages-error="workspace.messagesError.value"
      @load-older="workspace.loadOlderTurns"
      @quick-prompt="handleQuickPrompt"
      @retry-messages="workspace.retryTurnMessages"
      @preview-file="workspace.openFilePreview"
    />

    <template v-if="!workspace.conversationNotFound.value" #composer>
      <AppChatComposer
        ref="composerRef"
        :disabled="!workspace.inputEnabled.value"
        :loading="workspace.submitting.value"
        :max-length="workspace.maxMessageLength.value"
        :storage-enabled="workspace.storageEnabled.value"
        :max-upload-bytes="workspace.maxUploadBytes.value"
        :max-attachments="workspace.maxAttachmentsPerMessage.value"
        :conversation-key="workspace.current.value?.id ?? '__draft__'"
        :handle-local-drop="false"
        :placeholder="
          workspace.current.value === null
            ? '输入经营问题，开始新对话'
            : workspace.inputEnabled.value
              ? '给麦芽发送消息'
              : '正在等待当前回复完成'
        "
        :on-send="workspace.sendMessage"
        @preview-file="workspace.openFilePreview"
      />
    </template>

    <template v-if="workspace.hasWorkbenchCapabilities.value" #inspector>
      <AppWorkspaceSlot
        :conversation-id="workspace.current.value?.id ?? null"
        :storage-enabled="workspace.storageEnabled.value"
        @select-file="workspace.openFilePreview"
        @request-delete-file="requestPopoverDeleteFile"
        @load-more-files="workspace.loadMoreFiles"
        @retry-files="workspace.reloadFiles"
        @locate-file="handleLocateFile"
      />
    </template>
  </AppShell>

  <AppOverviewPopover
    v-if="showOverview"
    :open="workspace.overviewPopoverOpen.value"
    @close="workspace.closeOverviewPopover()"
    @pin="workspace.pinOverview()"
  >
    <AppOverviewBody
      :files="workspace.files.value"
      :filtered-files="workspace.filteredFiles.value"
      :counts="workspace.fileCounts.value"
      :filter-kind="workspace.fileFilterKind.value"
      :active-file-id="workspace.activeFileId.value"
      :loading="workspace.loadingFiles.value"
      :has-more="workspace.hasMoreFiles.value"
      :loading-more="workspace.loadingMoreFiles.value"
      :error="workspace.filesError.value"
      @select-file="workspace.openFilePreview"
      @delete-file="requestPopoverDeleteFile"
      @filter-change="workspace.setFileFilterKind"
      @load-more="workspace.loadMoreFiles"
      @retry="workspace.reloadFiles"
    />
  </AppOverviewPopover>

  <AppConfirmDialog
    :open="pendingNavigation !== null"
    title="放弃当前未发送的附件？"
    confirm-label="仍要切换"
    danger
    test-id="pending-upload-confirm-dialog"
    confirm-test-id="confirm-discard-uploads"
    @cancel="cancelPendingNavigation"
    @confirm="confirmPendingNavigation"
  >
    当前输入框仍有正在上传或待发送的附件，切换或新建对话将中止上传并清除这些暂存附件。
  </AppConfirmDialog>

  <AppConfirmDialog
    :open="pendingPopoverDeleteFile !== null"
    title="删除这个文件？"
    confirm-label="确认删除"
    loading-label="正在删除…"
    :loading="deletingPopoverFile"
    danger
    test-id="delete-file-confirm-dialog"
    confirm-test-id="confirm-delete-file"
    @cancel="cancelPopoverDeleteFile"
    @confirm="confirmPopoverDeleteFile"
  >
    将永久删除「<strong>{{ pendingPopoverDeleteFile?.filename }}</strong>」，删除后无法恢复。
  </AppConfirmDialog>

  <AppConfirmDialog
    :open="pendingDeleteConversation !== null"
    title="删除这个对话？"
    confirm-label="确认删除"
    loading-label="正在删除…"
    :loading="deletingConversation"
    danger
    test-id="delete-confirm-dialog"
    confirm-test-id="confirm-delete-conversation"
    @cancel="cancelRemoveConversation"
    @confirm="confirmRemoveConversation"
  >
    将永久删除「<strong>{{ pendingDeleteConversation?.title }}</strong>」及其全部消息记录，删除后无法恢复。
  </AppConfirmDialog>

  <AppShortcutsDialog
    :open="shortcutsOpen"
    @close="shortcutsOpen = false"
  />
</template>
