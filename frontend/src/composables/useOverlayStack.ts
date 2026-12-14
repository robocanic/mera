export type OverlayLayerOptions = Readonly<{
  id: symbol;
  modal?: boolean;
  lockScroll?: boolean;
  onEscape: () => void;
  onKeydown?: (event: KeyboardEvent) => void;
}>;

const overlayStack: OverlayLayerOptions[] = [];
let savedBodyOverflow: string | null = null;
let scrollLockCount = 0;
let keydownBound = false;

function dispatchOverlayKeydown(event: KeyboardEvent): void {
  const top = overlayStack[overlayStack.length - 1];
  if (top === undefined) {
    return;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();
    top.onEscape();
    return;
  }
  top.onKeydown?.(event);
}

function bindDocumentKeydown(): void {
  if (typeof document === "undefined" || keydownBound) {
    return;
  }
  document.addEventListener("keydown", dispatchOverlayKeydown, true);
  keydownBound = true;
}

function unbindDocumentKeydown(): void {
  if (typeof document === "undefined" || !keydownBound) {
    return;
  }
  document.removeEventListener("keydown", dispatchOverlayKeydown, true);
  keydownBound = false;
}

export function pushOverlayLayer(layer: OverlayLayerOptions): void {
  if (typeof document === "undefined") {
    return;
  }
  const existingIdx = overlayStack.findIndex((item) => item.id === layer.id);
  if (existingIdx !== -1) {
    const existing = overlayStack[existingIdx];
    overlayStack.splice(existingIdx, 1);
    if (existing?.lockScroll === true) {
      scrollLockCount = Math.max(0, scrollLockCount - 1);
    }
  }
  if (layer.lockScroll === true) {
    if (scrollLockCount === 0) {
      savedBodyOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    scrollLockCount += 1;
  }
  overlayStack.push(layer);
  bindDocumentKeydown();
}

export function removeOverlayLayer(id: symbol): void {
  if (typeof document === "undefined") {
    return;
  }
  const idx = overlayStack.findIndex((item) => item.id === id);
  if (idx === -1) {
    return;
  }
  const removed = overlayStack[idx];
  overlayStack.splice(idx, 1);
  if (removed?.lockScroll === true) {
    scrollLockCount = Math.max(0, scrollLockCount - 1);
    if (scrollLockCount === 0 && savedBodyOverflow !== null) {
      document.body.style.overflow = savedBodyOverflow;
      savedBodyOverflow = null;
    }
  }
  if (overlayStack.length === 0) {
    unbindDocumentKeydown();
  }
}

export function getOverlayStackDepth(): number {
  return overlayStack.length;
}

export function getActiveModalStackDepth(): number {
  let count = 0;
  for (const layer of overlayStack) {
    if (layer.modal === true) {
      count += 1;
    }
  }
  return count;
}
