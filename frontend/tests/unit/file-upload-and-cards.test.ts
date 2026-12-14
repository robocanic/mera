import { createSSRApp, defineComponent, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it, vi } from "vitest";

import AppAgentLoop from "@/components/AppAgentLoop.vue";
import AppChatComposer from "@/components/AppChatComposer.vue";
import AppFileCard from "@/components/AppFileCard.vue";
import AppMessageBubble from "@/components/AppMessageBubble.vue";
import { submitComposerDraft } from "@/components/composer";
import type { FileSummary } from "@/types";

const XSenderStub = defineComponent({
  name: "XSender",
  props: {
    disabled: Boolean,
    loading: Boolean,
    maxLength: Number,
    placeholder: String,
  },
  setup(_props, { slots }) {
    return () =>
      h("div", { class: "x-sender-stub" }, [
        h("div", { contenteditable: "true" }),
        slots["action-list"]?.(),
      ]);
  },
});

const BubbleStub = defineComponent({
  name: "Bubble",
  setup(_props, { slots }) {
    return () => h("div", { class: "bubble-stub" }, slots.content?.());
  },
});

const SAMPLE_ARTIFACT: FileSummary = {
  id: "502",
  conversation_id: "123",
  turn_id: "789",
  message_id: "458",
  tool_call_id: "call_persist_1",
  kind: "artifact",
  filename: "report.html",
  source_path: "outputs/report.html",
  mime_type: "text/html",
  size_bytes: 12480,
  etag: '"etag-502"',
  sha256: "a".repeat(64),
  url: "https://cdn.example.com/files/report.html",
  content_url: "/api/v1/files/502/content",
  created_at: "2026-12-07T09:01:00Z",
};

async function renderComponent(
  render: () => ReturnType<typeof h>,
): Promise<string> {
  const app = createSSRApp({ render });
  app.component("XSender", XSenderStub);
  app.component("Bubble", BubbleStub);
  return await renderToString(app);
}

describe("Composer upload toggle, AppAgentLoop file card lifecycle, and AppMessageBubble attachments", () => {
  it("hides attach button when storageEnabled=false and shows it when enabled", async () => {
    const disabledHtml = await renderComponent(() =>
      h(AppChatComposer, {
        disabled: false,
        loading: false,
        maxLength: 1000,
        storageEnabled: false,
        onSend: vi.fn().mockResolvedValue(undefined),
      }),
    );
    expect(disabledHtml).not.toContain('data-testid="composer-attach"');

    const enabledHtml = await renderComponent(() =>
      h(AppChatComposer, {
        disabled: false,
        loading: false,
        maxLength: 1000,
        storageEnabled: true,
        onSend: vi.fn().mockResolvedValue(undefined),
      }),
    );
    expect(enabledHtml).toContain('data-testid="composer-attach"');
    expect(enabledHtml).toContain("chat-composer__shell");
    expect(enabledHtml).toContain('aria-label="发送消息"');
    expect(enabledHtml).not.toContain("Enter 发送");
    expect(enabledHtml).not.toContain("支持拖拽文件至窗口");
  });

  it("allows file-only submit when hasFiles=true and rejects blank without files", async () => {
    const onSend = vi.fn().mockResolvedValue(undefined);
    const rejected = await submitComposerDraft("   ", 1000, false, onSend, false);
    expect(rejected.clearDraft).toBe(false);
    expect(rejected.error).toContain("请输入消息");
    expect(onSend).not.toHaveBeenCalled();

    const accepted = await submitComposerDraft("", 1000, false, onSend, true);
    expect(accepted.clearDraft).toBe(true);
    expect(accepted.error).toBeNull();
    expect(onSend).toHaveBeenCalledWith("");
  });

  it("lifts persist_and_show_file in AppAgentLoop from saving placeholder to ready card and failed card", async () => {
    const savingHtml = await renderComponent(() =>
      h(AppAgentLoop, {
        turnId: "789",
        requestMessageId: "456",
        streaming: true,
        items: [
          {
            kind: "tool",
            key: "tool:call_persist_1",
            toolCallId: "call_persist_1",
            name: "persist_and_show_file",
            argumentsText: '{"path":"outputs/report.html"}',
            result: null,
            status: "started",
            errorCode: null,
            errorMessage: null,
          },
        ],
        artifacts: [],
      }),
    );
    expect(savingHtml).toContain('data-file-state="saving"');
    expect(savingHtml).toContain("report.html");
    expect(savingHtml).toContain("正在保存文件");

    const readyHtml = await renderComponent(() =>
      h(AppAgentLoop, {
        turnId: "789",
        requestMessageId: "456",
        streaming: false,
        items: [
          {
            kind: "tool",
            key: "tool:call_persist_1",
            toolCallId: "call_persist_1",
            name: "persist_and_show_file",
            argumentsText: '{"path":"outputs/report.html"}',
            result: JSON.stringify({ ok: true, data: { file_id: "502" } }),
            status: "completed",
            errorCode: null,
            errorMessage: null,
          },
        ],
        artifacts: [SAMPLE_ARTIFACT],
      }),
    );
    expect(readyHtml).toContain('data-file-state="ready"');
    expect(readyHtml).toContain('data-file-id="502"');
    expect(readyHtml).toContain("/api/v1/files/502/content?disposition=attachment");

    const failedHtml = await renderComponent(() =>
      h(AppAgentLoop, {
        turnId: "789",
        requestMessageId: "456",
        streaming: false,
        items: [
          {
            kind: "tool",
            key: "tool:call_persist_err",
            toolCallId: "call_persist_err",
            name: "persist_and_show_file",
            argumentsText: '{"path":"missing.pdf"}',
            result: JSON.stringify({
              ok: false,
              error: { code: "file_not_found", message: "missing" },
            }),
            status: "completed",
            errorCode: null,
            errorMessage: null,
          },
        ],
        artifacts: [],
      }),
    );
    expect(failedHtml).toContain('data-file-state="failed"');
    expect(failedHtml).toContain("missing.pdf");
    expect(failedHtml).toContain("该文件不存在或已被删除");

    // Deleted historical artifact should NOT remain stuck in "saving" spinner
    const deletedArtifactHtml = await renderComponent(() =>
      h(AppAgentLoop, {
        turnId: "789",
        requestMessageId: "456",
        streaming: false,
        items: [
          {
            kind: "tool",
            key: "tool:call_persist_del",
            toolCallId: "call_persist_del",
            name: "persist_and_show_file",
            argumentsText: '{"path":"outputs/removed.pdf"}',
            result: JSON.stringify({ ok: true, data: { file_id: "999" } }),
            status: "completed",
            errorCode: null,
            errorMessage: null,
          },
        ],
        artifacts: [],
      }),
    );
    expect(deletedArtifactHtml).toContain('data-file-state="failed"');
    expect(deletedArtifactHtml).toContain("文件已删除或不可用");
    expect(deletedArtifactHtml).not.toContain('data-file-state="saving"');
  });

  it("renders detached user image/file attachments outside text bubble and muted deleted-attachment notice when blank", async () => {
    const withFilesHtml = await renderComponent(() =>
      h(AppMessageBubble, {
        messageId: "456",
        content: "",
        attachments: [SAMPLE_ARTIFACT],
      }),
    );
    expect(withFilesHtml).toContain('data-testid="file-card"');
    expect(withFilesHtml).toContain("report.html");
    expect(withFilesHtml).not.toContain("message-bubble__surface");
    expect(withFilesHtml).not.toContain('data-testid="deleted-attachments-notice"');

    const withImageAndTextHtml = await renderComponent(() =>
      h(AppMessageBubble, {
        messageId: "459",
        content: "请分析这张主图",
        attachments: [
          {
            ...SAMPLE_ARTIFACT,
            id: "503",
            kind: "upload",
            filename: "hero.png",
            mime_type: "image/png",
          },
        ],
      }),
    );
    expect(withImageAndTextHtml).toContain("message-bubble__image-tile");
    expect(withImageAndTextHtml).toContain('data-file-id="503"');
    expect(withImageAndTextHtml).toContain("message-bubble__surface");
    expect(withImageAndTextHtml).toContain("请分析这张主图");

    const deletedOnlyHtml = await renderComponent(() =>
      h(AppMessageBubble, {
        messageId: "457",
        content: "",
        attachments: [],
      }),
    );
    expect(deletedOnlyHtml).toContain('data-testid="deleted-attachments-notice"');
    expect(deletedOnlyHtml).toContain("附件已删除");

    const cardHtml = await renderComponent(() =>
      h(AppFileCard, {
        file: SAMPLE_ARTIFACT,
        state: "ready",
        showDelete: true,
      }),
    );
    expect(cardHtml).toContain("HTML");
    expect(cardHtml).toContain("12.2 KB");
    expect(cardHtml).toContain("删除文件");
  });
});
