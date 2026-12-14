import { describe, expect, it } from "vitest";

import {
  buildAgentLoopSegments,
  extractCopyableReplyText,
  parsePersistResultEnvelope,
  parsePersistTargetFilename,
} from "@/components/agent-loop-segments";
import type { MessageListAgentLoopItem } from "@/components/message-list-model";
import type { FileSummary } from "@/types";

const ARTIFACT: FileSummary = {
  id: "502",
  conversation_id: "123",
  turn_id: "789",
  message_id: "458",
  tool_call_id: "call_persist_1",
  kind: "artifact",
  filename: "report.html",
  source_path: "outputs/report.html",
  mime_type: "text/html",
  size_bytes: 128,
  etag: '"etag-502"',
  sha256: "a".repeat(64),
  url: "https://cdn.example.com/files/report.html",
  content_url: "/api/v1/files/502/content",
  created_at: "2026-12-13T07:00:00Z",
};

describe("agent-loop-segments pure helpers", () => {
  it("parses filename and path from persist_and_show_file arguments safely", () => {
    expect(
      parsePersistTargetFilename(JSON.stringify({ filename: "summary.md" })),
    ).toBe("summary.md");
    expect(
      parsePersistTargetFilename(
        JSON.stringify({ path: "outputs\\charts\\sales.csv" }),
      ),
    ).toBe("sales.csv");
    expect(parsePersistTargetFilename("not-json")).toBeNull();
  });

  it("parses ok and error envelopes from tool results", () => {
    expect(
      parsePersistResultEnvelope(
        JSON.stringify({ ok: true, data: { file_id: "502" } }),
      ),
    ).toEqual({ ok: true, fileId: "502", errorCode: null });

    expect(
      parsePersistResultEnvelope(
        JSON.stringify({ ok: false, error: { code: "file_not_found" } }),
      ),
    ).toEqual({ ok: false, fileId: null, errorCode: "file_not_found" });

    expect(parsePersistResultEnvelope(null)).toBeNull();
  });

  it("groups regular tools, lifts consecutive persist_and_show_file calls into file-card groups, and extracts copyable text", () => {
    const items: MessageListAgentLoopItem[] = [
      {
        kind: "tool",
        key: "tool:call_1",
        toolCallId: "call_1",
        name: "web_fetch",
        argumentsText: '{"url":"https://example.com"}',
        result: '{"ok":true}',
        status: "completed",
        errorCode: null,
        errorMessage: null,
      },
      {
        kind: "tool",
        key: "tool:call_persist_1",
        toolCallId: "call_persist_1",
        name: "persist_and_show_file",
        argumentsText: '{"path":"outputs/report.html"}',
        result: '{"ok":true,"data":{"file_id":"502"}}',
        status: "completed",
        errorCode: null,
        errorMessage: null,
      },
      {
        kind: "tool",
        key: "tool:call_persist_2",
        toolCallId: "call_persist_2",
        name: "persist_and_show_file",
        argumentsText: '{"path":"outputs/chart.png"}',
        result: null,
        status: "started",
        errorCode: null,
        errorMessage: null,
      },
      {
        kind: "assistant",
        key: "message:1",
        messageId: "1",
        content: "  第一段回复  ",
        streaming: false,
      },
      {
        kind: "assistant",
        key: "message:2",
        messageId: "2",
        content: "第二段回复",
        streaming: false,
      },
    ];

    const segments = buildAgentLoopSegments({
      items,
      artifacts: [ARTIFACT],
      streaming: true,
    });

    expect(segments.map((seg) => seg.kind)).toEqual([
      "tools",
      "file-card-group",
      "assistant",
      "assistant",
    ]);

    const group = segments[1];
    expect(group?.kind).toBe("file-card-group");
    if (group?.kind === "file-card-group") {
      expect(group.cards).toHaveLength(2);
      expect(group.cards[0]?.state).toBe("ready");
      expect(group.cards[0]?.file?.id).toBe("502");
      expect(group.cards[1]?.state).toBe("saving");
      expect(group.cards[1]?.filename).toBe("chart.png");
    }

    expect(extractCopyableReplyText(items)).toBe("第一段回复\n\n第二段回复");
  });
});
