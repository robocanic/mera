import { onBeforeUnmount, ref, type Ref } from "vue";

export interface UseResizablePaneOptions {
  readonly getWidth: () => number;
  readonly min: number;
  readonly max: () => number;
  readonly step?: number;
  readonly onResize: (width: number) => void;
}

export interface ResizablePaneHandle {
  readonly isResizing: Ref<boolean>;
  readonly onPointerDown: (event: PointerEvent) => void;
  readonly onKeydown: (event: KeyboardEvent) => void;
}

export function useResizablePane(
  options: UseResizablePaneOptions,
): ResizablePaneHandle {
  const isResizing = ref(false);
  const step = options.step ?? 24;

  let activeMove: ((event: PointerEvent) => void) | null = null;
  let activeEnd: (() => void) | null = null;
  let capturedTarget: HTMLElement | null = null;
  let capturedPointerId: number | null = null;

  function detachListeners(): void {
    if (typeof window !== "undefined") {
      if (activeMove !== null) {
        window.removeEventListener("pointermove", activeMove);
      }
      if (activeEnd !== null) {
        window.removeEventListener("pointerup", activeEnd);
        window.removeEventListener("pointercancel", activeEnd);
      }
    }
    if (capturedTarget !== null && capturedPointerId !== null) {
      try {
        if (capturedTarget.hasPointerCapture(capturedPointerId)) {
          capturedTarget.releasePointerCapture(capturedPointerId);
        }
      } catch {
        // Ignore capture release errors in non-browser/jsdom environments.
      }
    }
    activeMove = null;
    activeEnd = null;
    capturedTarget = null;
    capturedPointerId = null;
    isResizing.value = false;
  }

  function clamp(value: number): number {
    const upper = Math.max(options.min, options.max());
    return Math.round(Math.max(options.min, Math.min(upper, value)));
  }

  function onPointerDown(event: PointerEvent): void {
    if (typeof window === "undefined") {
      return;
    }
    event.preventDefault();
    detachListeners();
    isResizing.value = true;
    const startX = event.clientX;
    const startWidth = options.getWidth();

    if (event.currentTarget instanceof HTMLElement) {
      capturedTarget = event.currentTarget;
      capturedPointerId = event.pointerId;
      try {
        capturedTarget.setPointerCapture(event.pointerId);
      } catch {
        // Ignore unsupported pointer capture environments.
      }
    }

    activeMove = (moveEvent: PointerEvent): void => {
      const delta = startX - moveEvent.clientX;
      options.onResize(clamp(startWidth + delta));
    };
    activeEnd = (): void => {
      detachListeners();
    };

    window.addEventListener("pointermove", activeMove);
    window.addEventListener("pointerup", activeEnd);
    window.addEventListener("pointercancel", activeEnd);
  }

  function onKeydown(event: KeyboardEvent): void {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
      return;
    }
    event.preventDefault();
    const delta = event.key === "ArrowLeft" ? step : -step;
    options.onResize(clamp(options.getWidth() + delta));
  }

  onBeforeUnmount(() => {
    detachListeners();
  });

  return {
    isResizing,
    onPointerDown,
    onKeydown,
  };
}
