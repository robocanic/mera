<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  SquarePen,
  Upload,
} from "@lucide/vue";

import { useResizablePane } from "@/composables/useResizablePane";
import { formatModShortcut } from "@/utils/platform";

import AppAccountMenu from "./AppAccountMenu.vue";
import AppThemeToggle from "./AppThemeToggle.vue";

const props = withDefaults(
  defineProps<{
    displayName?: string | null;
    logoutLoading?: boolean;
    emptyStage?: boolean;
    inspectorWidth?: number | null;
    dropEnabled?: boolean;
  }>(),
  {
    displayName: null,
    logoutLoading: false,
    emptyStage: false,
    inspectorWidth: null,
    dropEnabled: false,
  },
);

const emit = defineEmits<{
  logout: [];
  create: [];
  openShortcuts: [];
  resizeInspector: [width: number];
  dropFiles: [files: File[]];
}>();

const mobileOpen = defineModel<boolean>("mobileOpen", { required: true });
const sidebarCollapsed = defineModel<boolean>("sidebarCollapsed", {
  required: true,
});
const inspectorOpen = defineModel<boolean>("inspectorOpen", {
  default: false,
});

defineSlots<{
  sidebar: () => unknown;
  header: () => unknown;
  banner?: () => unknown;
  default: () => unknown;
  composer?: () => unknown;
  inspector?: () => unknown;
}>();

const isCompactViewport = ref(false);
const isMediumViewport = ref(false);
const autoSoftCollapsed = ref(false);
const isDragOverlayActive = ref(false);

const {
  isResizing,
  onPointerDown: handleSplitterPointerDown,
  onKeydown: handleSplitterKeydown,
} = useResizablePane({
  getWidth: () => props.inspectorWidth ?? 480,
  min: 320,
  max: () =>
    typeof window !== "undefined"
      ? Math.min(760, Math.floor(window.innerWidth * 0.56))
      : 760,
  onResize: (width) => emit("resizeInspector", width),
});

const collapseShortcutHint = formatModShortcut("\\");
const newChatShortcutHint = formatModShortcut("K");

let compactQuery: MediaQueryList | null = null;
let mediumQuery: MediaQueryList | null = null;
let dragDepth = 0;

const shellStyle = computed((): Record<string, string> => {
  if (props.inspectorWidth === null || !Number.isFinite(props.inspectorWidth)) {
    return {};
  }
  const style: Record<string, string> = {};
  style["--inspector-width"] = `${Math.round(props.inspectorWidth)}px`;
  return style;
});

function handleCompactChange(event: MediaQueryListEvent): void {
  isCompactViewport.value = event.matches;
}

function handleMediumChange(event: MediaQueryListEvent): void {
  isMediumViewport.value = event.matches;
  if (event.matches && inspectorOpen.value && !sidebarCollapsed.value) {
    sidebarCollapsed.value = true;
    autoSoftCollapsed.value = true;
  } else if (!event.matches && autoSoftCollapsed.value) {
    sidebarCollapsed.value = false;
    autoSoftCollapsed.value = false;
  }
}

watch(
  inspectorOpen,
  (isOpen) => {
    if (!isMediumViewport.value) {
      return;
    }
    if (isOpen && !sidebarCollapsed.value) {
      sidebarCollapsed.value = true;
      autoSoftCollapsed.value = true;
    } else if (!isOpen && autoSoftCollapsed.value) {
      sidebarCollapsed.value = false;
      autoSoftCollapsed.value = false;
    }
  },
);

onMounted(() => {
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    compactQuery = window.matchMedia("(max-width: 1024px)");
    isCompactViewport.value = compactQuery.matches;
    compactQuery.addEventListener("change", handleCompactChange);

    mediumQuery = window.matchMedia(
      "(min-width: 1025px) and (max-width: 1439px)",
    );
    isMediumViewport.value = mediumQuery.matches;
    mediumQuery.addEventListener("change", handleMediumChange);
    if (mediumQuery.matches && inspectorOpen.value && !sidebarCollapsed.value) {
      sidebarCollapsed.value = true;
      autoSoftCollapsed.value = true;
    }
  }
});

onBeforeUnmount(() => {
  compactQuery?.removeEventListener("change", handleCompactChange);
  mediumQuery?.removeEventListener("change", handleMediumChange);
});

function handleManualCollapseLeft(): void {
  autoSoftCollapsed.value = false;
  sidebarCollapsed.value = true;
}

function handleManualExpandLeft(): void {
  autoSoftCollapsed.value = false;
  sidebarCollapsed.value = false;
}

function handleCreateFromHeader(): void {
  mobileOpen.value = false;
  emit("create");
}

function handleOpenShortcuts(): void {
  mobileOpen.value = false;
  emit("openShortcuts");
}

function hasFilePayload(event: DragEvent): boolean {
  const types = event.dataTransfer?.types;
  if (!types) {
    return false;
  }
  return Array.from(types).includes("Files");
}

function handleMainDragEnter(event: DragEvent): void {
  if (!props.dropEnabled || !hasFilePayload(event)) {
    return;
  }
  event.preventDefault();
  dragDepth += 1;
  isDragOverlayActive.value = true;
}

function handleMainDragOver(event: DragEvent): void {
  if (!props.dropEnabled || !hasFilePayload(event)) {
    return;
  }
  event.preventDefault();
  if (event.dataTransfer !== null) {
    event.dataTransfer.dropEffect = "copy";
  }
}

function handleMainDragLeave(event: DragEvent): void {
  if (!props.dropEnabled || !isDragOverlayActive.value) {
    return;
  }
  if (event.currentTarget === event.target || dragDepth > 0) {
    dragDepth = Math.max(0, dragDepth - 1);
  }
  if (dragDepth === 0) {
    isDragOverlayActive.value = false;
  }
}

function handleMainDrop(event: DragEvent): void {
  if (!props.dropEnabled || !hasFilePayload(event)) {
    return;
  }
  event.preventDefault();
  dragDepth = 0;
  isDragOverlayActive.value = false;
  const dropped = event.dataTransfer?.files;
  if (dropped && dropped.length > 0) {
    emit("dropFiles", Array.from(dropped));
  }
}
</script>

<template>
  <div
    class="app-shell"
    :class="{
      'app-shell--sidebar-collapsed': sidebarCollapsed,
      'app-shell--empty-stage': emptyStage,
      'app-shell--has-inspector': Boolean($slots.inspector),
      'app-shell--inspector-open': Boolean($slots.inspector) && inspectorOpen,
      'app-shell--resizing': isResizing,
    }"
    :style="shellStyle"
    data-testid="desktop-layout"
  >
    <div
      class="app-shell__sidebar"
      :aria-hidden="sidebarCollapsed || undefined"
      :inert="sidebarCollapsed || undefined"
    >
      <div class="app-shell__sidebar-inner">
        <button
          v-if="!sidebarCollapsed"
          type="button"
          class="icon-button app-shell__sidebar-collapse"
          aria-label="收起对话列表"
          :title="`收起对话列表 (${collapseShortcutHint})`"
          data-testid="sidebar-toggle"
          @click="handleManualCollapseLeft"
        >
          <PanelLeftClose :size="17" :stroke-width="1.75" aria-hidden="true" />
        </button>
        <div class="app-shell__sidebar-body">
          <slot name="sidebar" />
        </div>
        <footer class="app-shell__sidebar-footer">
          <AppAccountMenu
            :display-name="displayName"
            :logout-loading="logoutLoading"
            :show-shortcuts="true"
            @logout="emit('logout')"
            @open-shortcuts="handleOpenShortcuts"
          />
          <AppThemeToggle
            class="app-shell__theme-toggle"
            :size="16"
            test-id="theme-toggle"
          />
        </footer>
      </div>
    </div>

    <main
      class="app-shell__main"
      @dragenter="handleMainDragEnter"
      @dragover="handleMainDragOver"
      @dragleave="handleMainDragLeave"
      @drop="handleMainDrop"
    >
      <header class="app-shell__header">
        <div v-if="sidebarCollapsed" class="app-shell__collapsed-controls">
          <button
            type="button"
            class="icon-button app-shell__sidebar-expand"
            aria-label="展开对话列表"
            :title="`展开对话列表 (${collapseShortcutHint})`"
            data-testid="sidebar-toggle"
            @click="handleManualExpandLeft"
          >
            <PanelLeftOpen :size="17" :stroke-width="1.75" aria-hidden="true" />
          </button>
          <button
            type="button"
            class="icon-button app-shell__header-new"
            aria-label="新建对话"
            :title="`新建对话 (${newChatShortcutHint})`"
            @click="handleCreateFromHeader"
          >
            <SquarePen :size="16" :stroke-width="1.75" aria-hidden="true" />
          </button>
        </div>
        <button
          type="button"
          class="icon-button app-shell__menu"
          aria-label="打开对话列表"
          data-testid="mobile-menu"
          @click="mobileOpen = true"
        >
          <Menu :size="19" :stroke-width="1.75" aria-hidden="true" />
        </button>
        <slot name="header" />
        <button
          type="button"
          class="icon-button app-shell__mobile-new"
          aria-label="新建对话"
          title="新建对话"
          @click="handleCreateFromHeader"
        >
          <SquarePen :size="18" :stroke-width="1.75" aria-hidden="true" />
        </button>
      </header>
      <div v-if="$slots.banner" class="app-shell__banner">
        <slot name="banner" />
      </div>
      <div class="app-shell__content">
        <slot />
      </div>
      <footer v-if="$slots.composer" class="app-shell__composer">
        <slot name="composer" />
      </footer>

      <div
        v-if="isDragOverlayActive"
        class="app-shell__drop-overlay"
        aria-hidden="true"
        data-testid="workspace-drop-overlay"
      >
        <div class="app-shell__drop-card">
          <Upload :size="24" :stroke-width="1.8" aria-hidden="true" />
          <p class="app-shell__drop-title">松开即可添加至当前对话</p>
          <p class="app-shell__drop-sub">支持表格、图片、视频、PDF 与文档直传</p>
        </div>
      </div>
    </main>

    <aside
      v-if="$slots.inspector && !isCompactViewport"
      class="app-shell__inspector"
      :aria-hidden="!inspectorOpen || undefined"
      :inert="!inspectorOpen || undefined"
      aria-label="右侧工作台"
      data-testid="file-inspector"
    >
      <div
        v-if="inspectorOpen"
        class="app-shell__splitter"
        :class="{ 'app-shell__splitter--dragging': isResizing }"
        role="separator"
        aria-orientation="vertical"
        aria-label="调整右侧工作台宽度"
        tabindex="0"
        data-testid="workspace-slot-splitter"
        @pointerdown="handleSplitterPointerDown"
        @keydown="handleSplitterKeydown"
      ></div>
      <div class="app-shell__inspector-inner">
        <slot name="inspector" />
      </div>
    </aside>

    <ElDrawer
      v-model="mobileOpen"
      class="app-shell__drawer"
      direction="ltr"
      size="min(86vw, 20rem)"
      :with-header="false"
      aria-label="对话导航"
      data-testid="mobile-drawer"
    >
      <div class="app-shell__drawer-inner">
        <div class="app-shell__sidebar-body">
          <slot name="sidebar" />
        </div>
        <footer class="app-shell__sidebar-footer">
          <AppAccountMenu
            :display-name="displayName"
            :logout-loading="logoutLoading"
            :show-shortcuts="false"
            @logout="emit('logout')"
          />
          <AppThemeToggle class="app-shell__theme-toggle" :size="16" />
        </footer>
      </div>
    </ElDrawer>

    <ElDrawer
      v-if="$slots.inspector && isCompactViewport"
      v-model="inspectorOpen"
      class="app-shell__drawer app-shell__inspector-drawer"
      direction="rtl"
      size="min(94vw, 31rem)"
      :with-header="false"
      aria-label="右侧工作台"
      data-testid="mobile-file-inspector"
    >
      <div class="app-shell__inspector-inner">
        <slot name="inspector" />
      </div>
    </ElDrawer>
  </div>
</template>
