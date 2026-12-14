import { onBeforeUnmount, ref, type Ref } from "vue";

import { notifyError, notifyToast } from "@/errors";

export type CopyToClipboardState = Readonly<{
  copied: Ref<boolean>;
  copy: (text: string, successToast?: string) => Promise<boolean>;
}>;

export function useCopyToClipboard(
  resetDelayMs = 1500,
): CopyToClipboardState {
  const copied = ref(false);
  let resetTimer: ReturnType<typeof setTimeout> | null = null;

  function clearTimer(): void {
    if (resetTimer !== null) {
      clearTimeout(resetTimer);
      resetTimer = null;
    }
  }

  async function copy(text: string, successToast?: string): Promise<boolean> {
    if (typeof navigator === "undefined" || !navigator.clipboard) {
      notifyError(new Error("Clipboard unavailable"), "copy");
      return false;
    }
    try {
      await navigator.clipboard.writeText(text);
      copied.value = true;
      if (successToast !== undefined && successToast.length > 0) {
        notifyToast(successToast, "info");
      }
      clearTimer();
      resetTimer = setTimeout(() => {
        copied.value = false;
        resetTimer = null;
      }, resetDelayMs);
      return true;
    } catch (error: unknown) {
      notifyError(error, "copy");
      return false;
    }
  }

  onBeforeUnmount(() => {
    clearTimer();
  });

  return {
    copied,
    copy,
  };
}
