<script lang="ts">
import {
  getActiveModalStackDepth,
  pushOverlayLayer,
  removeOverlayLayer,
} from "@/composables/useOverlayStack";

export { getActiveModalStackDepth };
</script>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from "vue";

export type ModalSize = "sm" | "md" | "xl";

const props = withDefaults(
  defineProps<{
    open: boolean;
    titleId: string;
    describedById?: string;
    role?: "dialog" | "alertdialog";
    size?: ModalSize;
    flush?: boolean;
    danger?: boolean;
    closeDisabled?: boolean;
    noTransition?: boolean;
    testId?: string;
  }>(),
  {
    describedById: undefined,
    role: "dialog",
    size: "sm",
    flush: false,
    danger: false,
    closeDisabled: false,
    noTransition: false,
    testId: undefined,
  },
);

const emit = defineEmits<{
  close: [];
  afterLeave: [];
}>();

defineSlots<{
  default: () => unknown;
}>();

const isClient = typeof document !== "undefined";
const dialogRef = ref<HTMLElement | null>(null);
const modalId = Symbol("mera-modal");
let previouslyFocused: HTMLElement | null = null;
let isLocked = false;

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(",");

function getFocusableElements(): HTMLElement[] {
  if (dialogRef.value === null) {
    return [];
  }
  return Array.from(
    dialogRef.value.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
  );
}

function requestClose(): void {
  if (!props.closeDisabled) {
    emit("close");
  }
}

function handleTabTrap(event: KeyboardEvent): void {
  if (!props.open || event.key !== "Tab") {
    return;
  }
  const focusable = getFocusableElements();
  if (focusable.length === 0) {
    event.preventDefault();
    dialogRef.value?.focus();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (first === undefined || last === undefined) {
    return;
  }
  const active =
    typeof document !== "undefined" ? document.activeElement : null;
  if (event.shiftKey) {
    if (active === first || !dialogRef.value?.contains(active)) {
      event.preventDefault();
      last.focus();
    }
  } else if (active === last || !dialogRef.value?.contains(active)) {
    event.preventDefault();
    first.focus();
  }
}

function lockBackground(): void {
  if (typeof document === "undefined" || isLocked) {
    return;
  }
  isLocked = true;
  previouslyFocused =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
  pushOverlayLayer({
    id: modalId,
    modal: true,
    lockScroll: true,
    onEscape: requestClose,
    onKeydown: handleTabTrap,
  });
}

function unlockBackground(): void {
  if (typeof document === "undefined" || !isLocked) {
    return;
  }
  isLocked = false;
  removeOverlayLayer(modalId);
  if (previouslyFocused !== null && previouslyFocused.isConnected) {
    previouslyFocused.focus();
  }
  previouslyFocused = null;
}

function focusContent(): void {
  if (!props.open) {
    return;
  }
  const firstFocusable = getFocusableElements()[0];
  if (firstFocusable !== undefined) {
    firstFocusable.focus();
  } else {
    dialogRef.value?.focus();
  }
}

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      lockBackground();
      await nextTick();
      focusContent();
    } else {
      unlockBackground();
    }
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  unlockBackground();
});

defineExpose({
  focusContent,
});
</script>

<template>
  <Teleport to="body" :disabled="!isClient">
    <Transition
      :css="!props.noTransition"
      :name="props.noTransition ? undefined : 'mera-fade'"
      @after-leave="emit('afterLeave')"
    >
      <div
        v-if="props.open"
        class="mera-dialog-backdrop"
        :class="{ 'mera-dialog-backdrop--xl': props.size === 'xl' }"
        role="presentation"
        @click.self="requestClose"
      >
        <section
          ref="dialogRef"
          class="mera-dialog"
          :class="[
            `mera-dialog--${props.size}`,
            {
              'mera-dialog--danger': props.danger,
              'mera-dialog--flush': props.flush,
            },
          ]"
          :role="props.role"
          aria-modal="true"
          :aria-labelledby="props.titleId"
          :aria-describedby="props.describedById"
          :data-testid="props.testId"
          tabindex="-1"
        >
          <slot />
        </section>
      </div>
    </Transition>
  </Teleport>
</template>
