export type ComposerSubmissionResult = Readonly<{
  clearDraft: boolean;
  error: string | null;
}>;

export async function submitComposerDraft(
  draft: string,
  maxLength: number,
  disabled: boolean,
  onSend: (content: string) => Promise<void>,
  hasFiles = false,
): Promise<ComposerSubmissionResult> {
  const content = draft.trim();
  if (content.length === 0 && !hasFiles) {
    return {
      clearDraft: false,
      error: "请输入消息后再发送。",
    };
  }
  if (content.length > maxLength) {
    return {
      clearDraft: false,
      error: `消息不能超过 ${maxLength} 个字符。`,
    };
  }
  if (disabled) {
    return {
      clearDraft: false,
      error: null,
    };
  }
  try {
    await onSend(content);
    return {
      clearDraft: true,
      error: null,
    };
  } catch {
    // Server/network send errors are surfaced once via L2 Toast; preserve draft here without duplicating copy.
    return {
      clearDraft: false,
      error: null,
    };
  }
}
