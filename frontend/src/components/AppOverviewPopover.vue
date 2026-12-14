<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { Pin } from "@lucide/vue";

import {
  getActiveModalStackDepth,
  pushOverlayLayer,
  removeOverlayLayer,
} from "@/composables/useOverlayStack";

const props = defineProps<{
  open: boolean;
}>();

const emit = defineEmits<{
  close: [];
  pin: [];
}>();

defineSlots<{
  default: () => unknown;
}>();

const isClient = typeof document !== "undefined";
const popoverRef = ref<HTMLElement | null>(null);
const overlayId = Symbol("mera-overview-popover");

function handleDocumentPointerDown(event: PointerEvent): void {
  if (!props.open || getActiveModalStackDepth() > 0) {
    return;
  }
  const target = event.target;
  if (!(target instanceof Node)) {
    return;
  }
  if (popoverRef.value?.contains(target)) {
    return;
  }
  if (
    target instanceof Element &&
    target.closest('[data-overview-trigger="true"]') !== null
  ) {
    return;
  }
  emit("close");
}

function bindListeners(): void {
  if (typeof document === "undefined") {
    return;
  }
  document.addEventListener("pointerdown", handleDocumentPointerDown, true);
  pushOverlayLayer({
    id: overlayId,
    modal: false,
    lockScroll: false,
    onEscape: () => emit("close"),
  });
}

function unbindListeners(): void {
  if (typeof document === "undefined") {
    return;
  }
  document.removeEventListener("pointerdown", handleDocumentPointerDown, true);
  removeOverlayLayer(overlayId);
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      bindListeners();
    } else {
      unbindListeners();
    }
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  unbindListeners();
});
</script>

<template>
  <Teleport to="body" :disabled="!isClient">
    <Transition name="mera-pop">
      <section
        v-if="props.open"
        ref="popoverRef"
        class="overview-popover"
        role="dialog"
        aria-label="本对话总览"
        data-testid="overview-popover"
      >
        <header class="overview-popover__header">
          <h3 class="overview-popover__title">总览</h3>
          <div class="overview-popover__actions">
            <button
              type="button"
              class="icon-button overview-popover__icon-btn"
              aria-label="钉住总览到右侧槽位"
              title="钉住到右侧"
              data-testid="overview-pin"
              @click="emit('pin')"
            >
              <Pin :size="14" :stroke-width="1.75" aria-hidden="true" />
            </button>
          </div>
        </header>
        <div class="overview-popover__body">
          <slot />
        </div>
      </section>
    </Transition>
  </Teleport>
</template>
