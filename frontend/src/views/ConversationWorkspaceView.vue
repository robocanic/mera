<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { FolderOpen, X } from "@lucide/vue";

import {
  AppBrandMark,
  AppChatComposer,
  AppConfirmDialog,
  AppConversationSidebar,
  AppFileCard,
  AppMessageList,
  AppShell,
  AppShortcutsDialog,
  AppStatusBanner,
} from "@/components";
import { useWorkspaceShortcuts } from "@/composables";
import { notifyError } from "@/errors";
import { useSessionStore } from "@/stores";

import { useConversationWorkspace } from "./useConversationWorkspace";

const route = useRoute();
const workspace = useConversationWorkspace();
const session = useSessionStore();
const mobileOpen = ref(false);
const sidebarCollapsed = ref(false);
const shortcutsOpen = ref(false);
const pendingDeleteId = ref<string | null>(null);
const deletingConversation = ref(false);
const composerRef = ref<InstanceType<typeof AppChatComposer> | null>(null);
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

async function selectConversation(conversationId: string): Promise<void> {
  mobileOpen.value = false;
  composerRef.value?.cancelPendingUploads();
  await workspace.navigateToConversation(conversationId);
}

async function handleCreateConversation(): Promise<void> {
  mobileOpen.value = false;
  composerRef.value?.cancelPendingUploads();
  await workspace.createConversation();
  await nextTick();
  composerRef.value?.focus();
}

async function handleQuickPrompt(prompt: string): Promise<void> {
  if (!workspace.inputEnabled.value || workspace.submitting.value) {
    return;
  }
  try {
    await workspace.sendMessage(prompt);
  } catch {
    // Error is surfaced once via L2 Toast in workspace.sendMessage.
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
  onEscape: () => {
    if (shortcutsOpen.value) {
      shortcutsOpen.value = false;
      return;
    }
    if (pendingDeleteId.value !== null) {
      cancelRemoveConversation();
      return;
    }
    if (workspace.inspectorOpen.value) {
      workspace.closeFileInspector();
    }
  },
});

watch(
  () => route.params.conversationId,
  (next, previous) => {
    const nextId = typeof next === "string" ? next : null;
    const previousId = typeof previous === "string" ? previous : null;
    if (nextId !== null && nextId !== previousId) {
      composerRef.value?.cancelPendingUploads();
      void workspace.openConversation(nextId);
    } else if (nextId === null && previousId !== null) {
      composerRef.value?.cancelPendingUploads();
      workspace.enterDraft();
    }
  },
);

onMounted(() => {
  void initialize();
});

onBeforeUnmount(() => {
  workspace.disconnect();
});
</script>

<template>
  <AppShell
    v-model:mobile-open="mobileOpen"
    v-model:sidebar-collapsed="sidebarCollapsed"
    v-model:inspector-open="inspectorOpenModel"
    :display-name="session.user?.display_name ?? null"
    :logout-loading="session.loading"
    :empty-stage="isEmptyStage"
    @logout="logout"
    @create="handleCreateConversation"
    @open-shortcuts="shortcutsOpen = true"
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
        <button
          v-if="workspace.storageEnabled.value"
          type="button"
          class="icon-button workspace-header__files-toggle"
          :class="{ 'workspace-header__files-toggle--active': workspace.inspectorOpen.value }"
          :aria-expanded="workspace.inspectorOpen.value"
          aria-label="打开文件与预览侧栏"
          title="文件与预览"
          data-testid="files-inspector-toggle"
          @click="workspace.toggleFileInspector()"
        >
          <FolderOpen :size="16" :stroke-width="1.8" aria-hidden="true" />
          <span
            v-if="workspace.files.value.length > 0"
            class="workspace-header__files-badge"
          >
            {{ workspace.files.value.length }}
          </span>
        </button>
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
      :turns="workspace.turns.value"
      :active-turn-id="workspace.activeTurnId.value"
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

    <template v-if="workspace.storageEnabled.value" #inspector>
      <section class="file-inspector-shell">
        <header class="file-inspector-shell__header">
          <h3>文件与预览</h3>
          <button
            type="button"
            class="icon-button"
            aria-label="关闭文件侧栏"
            data-testid="files-inspector-close"
            @click="workspace.closeFileInspector()"
          >
            <X :size="16" :stroke-width="1.8" aria-hidden="true" />
          </button>
        </header>
        <div class="file-inspector-shell__body">
          <div v-if="workspace.selectedFile.value" class="file-inspector-shell__selected">
            <AppFileCard
              :file="workspace.selectedFile.value"
              state="ready"
              active
            />
          </div>
          <div v-if="workspace.files.value.length > 0" class="file-inspector-shell__list">
            <AppFileCard
              v-for="item in workspace.filteredFiles.value"
              :key="item.id"
              :file="item"
              state="ready"
              compact
              show-delete
              :active="workspace.selectedFile.value?.id === item.id"
              @preview="workspace.openFilePreview"
              @delete="workspace.deleteFile"
            />
          </div>
          <p v-else class="file-inspector-shell__empty">
            当前对话还没有文件。上传附件或让麦芽生成文档后，将在此处展示。
          </p>
        </div>
      </section>
    </template>
  </AppShell>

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
