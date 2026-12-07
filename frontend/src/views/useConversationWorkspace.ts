import { computed, ref, type ComputedRef, type Ref } from "vue";
import {
  type RouteLocationNormalizedLoaded,
  type Router,
  useRoute,
  useRouter,
} from "vue-router";

import { ApiError } from "@/api";
import { useConversationStreaming } from "@/composables";
import { notifyError, notifyToast } from "@/errors";
import {
  type FileFilterKind,
  type StreamingAssistant,
  type ToolDisplay,
  type TurnViewModel,
  useConversationStore,
  useFileStore,
  useSessionStore,
  useTurnStore,
} from "@/stores";
import type {
  ConversationResponse,
  ConversationSummary,
  EntityId,
  FileSummary,
} from "@/types";

export type WorkspaceStatus = Readonly<{
  kind: "reconnecting" | "recovery";
  message: string;
  actionLabel?: string;
}>;

export type OpenConversationOptions = Readonly<{
  force?: boolean;
}>;

export type ConversationWorkspace = Readonly<{
  conversations: ComputedRef<readonly ConversationSummary[]>;
  current: ComputedRef<ConversationResponse | null>;
  turns: ComputedRef<readonly TurnViewModel[]>;
  activeTurnId: ComputedRef<EntityId | null>;
  streamingMessages: ComputedRef<readonly StreamingAssistant[]>;
  tools: ComputedRef<readonly ToolDisplay[]>;
  loadingConversations: ComputedRef<boolean>;
  loadingTurns: ComputedRef<boolean>;
  loadingOlderTurns: ComputedRef<boolean>;
  hasMoreConversations: ComputedRef<boolean>;
  hasMoreTurns: ComputedRef<boolean>;
  messagesError: ComputedRef<string | null>;
  conversationNotFound: Ref<boolean>;
  inputEnabled: ComputedRef<boolean>;
  maxMessageLength: ComputedRef<number>;
  storageEnabled: ComputedRef<boolean>;
  maxUploadBytes: ComputedRef<number>;
  maxAttachmentsPerMessage: ComputedRef<number>;
  files: ComputedRef<readonly FileSummary[]>;
  filteredFiles: ComputedRef<readonly FileSummary[]>;
  loadingFiles: ComputedRef<boolean>;
  hasMoreFiles: ComputedRef<boolean>;
  loadingMoreFiles: ComputedRef<boolean>;
  filesError: ComputedRef<string | null>;
  fileFilterKind: ComputedRef<FileFilterKind>;
  inspectorOpen: ComputedRef<boolean>;
  selectedFile: ComputedRef<FileSummary | null>;
  status: ComputedRef<WorkspaceStatus | null>;
  submitting: Ref<boolean>;
  initialize: () => Promise<void>;
  openConversation: (
    conversationId: EntityId,
    options?: OpenConversationOptions,
  ) => Promise<void>;
  navigateToConversation: (conversationId: EntityId) => Promise<void>;
  createConversation: () => Promise<void>;
  renameConversation: (conversationId: EntityId, title: string) => Promise<void>;
  removeConversation: (conversationId: EntityId) => Promise<void>;
  loadMore: () => Promise<void>;
  loadOlderTurns: () => Promise<void>;
  retryTurnMessages: () => Promise<void>;
  sendMessage: (
    content: string,
    fileIds?: readonly EntityId[],
  ) => Promise<void>;
  openFilePreview: (file: FileSummary) => void;
  selectFile: (file: FileSummary | null) => void;
  toggleFileInspector: (open?: boolean) => void;
  closeFileInspector: () => void;
  setFileFilterKind: (kind: FileFilterKind) => void;
  loadMoreFiles: () => Promise<void>;
  reloadFiles: () => Promise<void>;
  deleteFile: (file: FileSummary) => Promise<void>;
  recoverStream: () => Promise<void>;
  enterDraft: () => void;
  disconnect: () => void;
}>;

export function useConversationWorkspace(
  router: Router = useRouter(),
  fallbackRoute?: RouteLocationNormalizedLoaded,
): ConversationWorkspace {
  const session = useSessionStore();
  const conversations = useConversationStore();
  const fileStore = useFileStore();
  const turnStore = useTurnStore();
  const streaming = useConversationStreaming();
  const initialRoute = fallbackRoute ?? useRoute();
  const conversationNotFound = ref(false);
  const submitting = ref(false);
  let latestNavigationToken = 0;
  let navigationQueue: Promise<void> = Promise.resolve();

  function activeRoute(): RouteLocationNormalizedLoaded {
    return router.currentRoute.value ?? initialRoute;
  }

  const currentId = computed(() => conversations.current?.id ?? null);
  const isDraftConversation = computed(
    () =>
      !conversationNotFound.value &&
      currentId.value === null &&
      readConversationId(activeRoute()) === null,
  );
  const inputEnabled = computed(
    () =>
      !conversationNotFound.value &&
      ((isDraftConversation.value && session.isAuthenticated) ||
        (conversations.current !== null && streaming.inputEnabled.value)) &&
      !submitting.value,
  );
  const maxMessageLength = computed(
    () => session.config?.max_message_length ?? 16_000,
  );
  const storageEnabled = computed(
    () => session.config?.storage_enabled ?? false,
  );
  const maxUploadBytes = computed(
    () => session.config?.max_upload_bytes ?? 536_870_912,
  );
  const maxAttachmentsPerMessage = computed(
    () => session.config?.max_attachments_per_message ?? 10,
  );
  const files = computed<readonly FileSummary[]>(() =>
    fileStore.filesForConversation(currentId.value),
  );
  const filteredFiles = computed<readonly FileSummary[]>(() =>
    fileStore.filteredFilesForConversation(currentId.value),
  );
  const loadingFiles = computed(() =>
    fileStore.isLoadingForConversation(currentId.value),
  );
  const hasMoreFiles = computed(() =>
    fileStore.hasMoreForConversation(currentId.value),
  );
  const loadingMoreFiles = computed(() =>
    fileStore.isLoadingMoreForConversation(currentId.value),
  );
  const filesError = computed(() =>
    fileStore.errorForConversation(currentId.value),
  );
  const fileFilterKind = computed(() => fileStore.filterKind);
  const inspectorOpen = computed(() => fileStore.inspectorOpen);
  const selectedFile = computed(() => fileStore.selectedFile);
  const status = computed<WorkspaceStatus | null>(() => {
    if (streaming.connectionState.value === "reconnecting") {
      return {
        kind: "reconnecting",
        message:
          streaming.transportError.value ?? "实时连接已中断，正在尝试重新连接…",
      };
    }
    if (
      streaming.isStreamReset.value &&
      conversations.current?.agent_status === "running"
    ) {
      return {
        kind: "recovery",
        message: "实时流已中断，回复可能仍在后台进行。点击重新连接以同步最新状态。",
        actionLabel: "重新连接流",
      };
    }
    return null;
  });

  async function initialize(): Promise<void> {
    conversationNotFound.value = false;
    try {
      if (session.status === "unknown") {
        await session.bootstrap();
      }
      await conversations.loadInitial();
      const routeId = readConversationId(activeRoute());
      if (routeId !== null) {
        await openConversation(routeId);
      } else {
        conversations.clearCurrent();
      }
    } catch (error: unknown) {
      notifyError(error, "conversation_list");
    }
  }

  function openConversation(
    conversationId: EntityId,
    options: OpenConversationOptions = {},
  ): Promise<void> {
    const token = ++latestNavigationToken;
    const operation = navigationQueue.then(async () => {
      if (token !== latestNavigationToken) {
        return;
      }
      if (
        !options.force &&
        conversations.current?.id === conversationId &&
        (conversations.current.agent_status !== "running" ||
          streaming.isStreamingConversation(conversationId))
      ) {
        conversationNotFound.value = false;
        return;
      }
      conversationNotFound.value = false;
      fileStore.resetSelection();
      try {
        await streaming.selectConversation(conversationId);
        if (storageEnabled.value) {
          void fileStore.loadForConversation(conversationId).catch(() => undefined);
        }
      } catch (error: unknown) {
        if (token !== latestNavigationToken) {
          return;
        }
        if (isConversationNotFoundError(error)) {
          conversations.clearCurrent();
          conversationNotFound.value = true;
          return;
        }
        notifyError(error, "conversation_open");
      } finally {
        if (token !== latestNavigationToken) {
          streaming.disconnect();
        }
      }
    });
    navigationQueue = operation;
    return operation;
  }

  async function navigateToConversation(conversationId: EntityId): Promise<void> {
    await router.push(conversationPath(conversationId));
  }

  async function createConversation(): Promise<void> {
    invalidateNavigation();
    await navigationQueue;
    conversationNotFound.value = false;
    fileStore.resetSelection();
    conversations.clearCurrent();
    await router.push("/");
  }

  async function renameConversation(
    conversationId: EntityId,
    title: string,
  ): Promise<void> {
    const normalized = title.trim();
    if (normalized.length === 0) {
      notifyToast("对话标题不能为空。", "warning");
      return;
    }
    try {
      await conversations.rename(conversationId, { title: normalized });
    } catch (error: unknown) {
      notifyError(error, "conversation_rename");
    }
  }

  async function removeConversation(conversationId: EntityId): Promise<void> {
    const removedCurrent = conversations.current?.id === conversationId;
    try {
      await conversations.remove(conversationId);
      streaming.clearConversationTurns(conversationId);
      fileStore.clearConversation(conversationId);
      if (!removedCurrent) {
        return;
      }
      streaming.disconnect();
      conversationNotFound.value = false;
      const next = conversations.items[0];
      await router.push(next === undefined ? "/" : conversationPath(next.id));
    } catch (error: unknown) {
      notifyError(error, "conversation_delete");
    }
  }

  async function loadMore(): Promise<void> {
    try {
      await conversations.loadMore();
    } catch (error: unknown) {
      notifyError(error, "conversation_list");
    }
  }

  async function loadOlderTurns(): Promise<void> {
    try {
      await streaming.loadOlderTurns();
    } catch (error: unknown) {
      notifyError(error, "turn_load");
    }
  }

  async function retryTurnMessages(): Promise<void> {
    await streaming.retryTurnMessages();
  }

  async function sendMessage(
    content: string,
    fileIds?: readonly EntityId[],
  ): Promise<void> {
    if (!inputEnabled.value) {
      const warning = "请等待当前回复完成后再发送消息。";
      notifyToast(warning, "warning");
      throw new Error(warning);
    }
    submitting.value = true;
    const wasDraft = conversations.current === null;
    try {
      const submission = await streaming.send(content, fileIds);
      conversationNotFound.value = false;
      if (wasDraft) {
        await router.replace(conversationPath(submission.conversation.id));
      }
    } catch (error: unknown) {
      notifyError(error, "turn_send");
      throw error;
    } finally {
      submitting.value = false;
    }
  }

  function openFilePreview(file: FileSummary): void {
    fileStore.openPreview(file);
  }

  function selectFile(file: FileSummary | null): void {
    fileStore.selectFile(file);
  }

  function toggleFileInspector(open?: boolean): void {
    fileStore.toggleInspector(open);
    if (
      fileStore.inspectorOpen &&
      storageEnabled.value &&
      currentId.value !== null &&
      !fileStore.byConversation[currentId.value]?.loaded
    ) {
      void fileStore.loadForConversation(currentId.value).catch(() => undefined);
    }
  }

  function closeFileInspector(): void {
    fileStore.closeInspector();
  }

  function setFileFilterKind(kind: FileFilterKind): void {
    fileStore.setFilterKind(kind);
  }

  async function loadMoreFiles(): Promise<void> {
    const id = currentId.value;
    if (id === null) {
      return;
    }
    try {
      await fileStore.loadMore(id);
    } catch (error: unknown) {
      notifyError(error, "file_list");
    }
  }

  async function reloadFiles(): Promise<void> {
    const id = currentId.value;
    if (id === null || !storageEnabled.value) {
      return;
    }
    try {
      await fileStore.loadForConversation(id);
    } catch (error: unknown) {
      notifyError(error, "file_list");
    }
  }

  async function deleteFile(file: FileSummary): Promise<void> {
    const convId = file.conversation_id ?? currentId.value;
    try {
      await fileStore.deleteFile(file.id, convId);
      if (convId !== null) {
        turnStore.removeFileFromConversation(convId, file.id);
      }
    } catch (error: unknown) {
      notifyError(error, "file_delete");
      throw error;
    }
  }

  async function recoverStream(): Promise<void> {
    const id = currentId.value;
    if (id === null) {
      return;
    }
    await openConversation(id, { force: true });
  }

  function invalidateNavigation(): void {
    latestNavigationToken += 1;
    streaming.disconnect();
  }

  function enterDraft(): void {
    invalidateNavigation();
    conversationNotFound.value = false;
    fileStore.resetSelection();
    conversations.clearCurrent();
  }

  return {
    conversations: computed(() => conversations.items),
    current: computed(() => conversations.current),
    turns: streaming.turns,
    activeTurnId: streaming.activeTurnId,
    streamingMessages: streaming.streamingMessages,
    tools: streaming.tools,
    loadingConversations: computed(() => conversations.loading),
    loadingTurns: streaming.loadingTurns,
    loadingOlderTurns: streaming.loadingOlderTurns,
    hasMoreConversations: computed(() => conversations.nextCursor !== null),
    hasMoreTurns: streaming.hasMoreTurns,
    messagesError: streaming.messagesError,
    conversationNotFound,
    inputEnabled,
    maxMessageLength,
    storageEnabled,
    maxUploadBytes,
    maxAttachmentsPerMessage,
    files,
    filteredFiles,
    loadingFiles,
    hasMoreFiles,
    loadingMoreFiles,
    filesError,
    fileFilterKind,
    inspectorOpen,
    selectedFile,
    status,
    submitting,
    initialize,
    openConversation,
    navigateToConversation,
    createConversation,
    renameConversation,
    removeConversation,
    loadMore,
    loadOlderTurns,
    retryTurnMessages,
    sendMessage,
    openFilePreview,
    selectFile,
    toggleFileInspector,
    closeFileInspector,
    setFileFilterKind,
    loadMoreFiles,
    reloadFiles,
    deleteFile,
    recoverStream,
    enterDraft,
    disconnect: invalidateNavigation,
  };
}

export function readConversationId(
  route: RouteLocationNormalizedLoaded,
): EntityId | null {
  const value = route.params.conversationId;
  return typeof value === "string" && /^[1-9][0-9]*$/u.test(value)
    ? value
    : null;
}

export function conversationPath(conversationId: EntityId): string {
  return `/c/${encodeURIComponent(conversationId)}`;
}

function isConversationNotFoundError(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.code === "conversation_not_found" || error.status === 404)
  );
}
