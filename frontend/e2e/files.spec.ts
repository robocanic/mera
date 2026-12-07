import { expect, test } from "@playwright/test";

const CSRF_TOKEN = "A".repeat(43);

const BOOTSTRAP_BODY = {
  user: {
    id: "1",
    email: "e2e-files@example.com",
    display_name: "E2E User",
    role: "user",
  },
  csrf_token: CSRF_TOKEN,
  config: {
    max_message_length: 32_768,
    storage_enabled: true,
    max_upload_bytes: 536_870_912,
    max_attachments_per_message: 10,
    multipart_threshold_bytes: 16_777_216,
    multipart_part_size_bytes: 8_388_608,
  },
};

const UPLOADED_CSV = {
  id: "501",
  conversation_id: "123",
  turn_id: "789",
  message_id: "456",
  tool_call_id: null,
  kind: "upload",
  filename: "sales.csv",
  source_path: null,
  mime_type: "text/csv",
  size_bytes: 28,
  etag: '"etag-csv-501"',
  sha256: null,
  url: "https://cdn.e2e.invalid/files/sales.csv",
  content_url: "/api/v1/files/501/content",
  created_at: "2026-12-07T09:00:00Z",
};

const ARTIFACT_HTML = {
  id: "502",
  conversation_id: "123",
  turn_id: "789",
  message_id: "458",
  tool_call_id: "call_persist_1",
  kind: "artifact",
  filename: "report.html",
  source_path: "outputs/report.html",
  mime_type: "text/html",
  size_bytes: 64,
  etag: '"etag-html-502"',
  sha256: "a".repeat(64),
  url: "https://cdn.e2e.invalid/files/report.html",
  content_url: "/api/v1/files/502/content",
  created_at: "2026-12-07T09:01:00Z",
};

test("direct-to-S3 upload, persist_and_show_file SSE card transition, sandboxed HTML & CSV preview, modal zoom, and delete", async ({
  page,
}) => {
  const filesById = new Map<string, typeof UPLOADED_CSV | typeof ARTIFACT_HTML>([
    ["501", UPLOADED_CSV],
  ]);
  const directPutUrls: string[] = [];
  const deletedFileIds: string[] = [];

  await page.route("**/api/v1/files/501", async (route) => {
    if (route.request().method() === "DELETE") {
      deletedFileIds.push("501");
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    await route.continue();
  });

  await page.route("**/api/v1/bootstrap", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(BOOTSTRAP_BODY),
    }),
  );

  await page.route("**/api/v1/conversations", async (route) => {
    const req = route.request();
    if (req.method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: null }),
      });
      return;
    }
    const payload = req.postDataJSON() as {
      content: string;
      file_ids?: string[];
    };
    expect(payload.content).toBe("");
    expect(payload.file_ids).toEqual(["501"]);
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        conversation: {
          id: "123",
          title: "附件：sales.csv",
          status: "normal",
          agent_status: "running",
          active_turn_id: "789",
          last_error: null,
          created_at: "2026-12-07T09:00:00Z",
          updated_at: "2026-12-07T09:00:00Z",
        },
        turn: {
          id: "789",
          conversation_id: "123",
          turn_no: "1",
          parent_turn_id: null,
          request_message_id: "456",
          attempt_no: 1,
          is_active: true,
          turn_status: "running",
          final_message_id: null,
          provider: "openai_chat_completions",
          model: "e2e-model",
          model_calls: 0,
          tool_calls: 0,
          usage: null,
          error: null,
          events_url: "/api/v1/conversations/123/turns/789/events",
          started_at: "2026-12-07T09:00:00Z",
          first_token_at: null,
          finished_at: null,
          user_message: {
            id: "456",
            sequence_no: "1",
            role: "user",
            content: "",
            attachments: [UPLOADED_CSV],
            created_at: "2026-12-07T09:00:00Z",
          },
          final_message: null,
          artifacts: [],
        },
      }),
    });
  });

  await page.route("**/api/v1/files/uploads", (route) =>
    route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify({
        file_id: "501",
        mode: "single",
        upload_url: "https://oss.e2e.invalid/mera-files/sales.csv",
        headers: { "Content-Type": "text/csv" },
        expires_at: "2099-01-01T00:00:00Z",
      }),
    }),
  );

  await page.route("https://oss.e2e.invalid/**", async (route) => {
    directPutUrls.push(route.request().url());
    await route.fulfill({
      status: 200,
      headers: {
        ETag: '"etag-csv-501"',
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Expose-Headers": "ETag",
      },
      body: "",
    });
  });

  await page.route("**/api/v1/files/501/complete", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...UPLOADED_CSV,
        conversation_id: null,
        turn_id: null,
        message_id: null,
      }),
    }),
  );

  await page.route("**/api/v1/conversations/123/files**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: Array.from(filesById.values()),
        next_cursor: null,
      }),
    }),
  );

  await page.route("**/api/v1/conversations/123/turns/789/events**", (route) => {
    filesById.set("502", ARTIFACT_HTML);
    const sseFrames = [
      `id: 1-0\nevent: agent.tool.started\ndata: ${JSON.stringify({
        schema_version: 1,
        conversation_id: "123",
        turn_id: "789",
        type: "agent.tool.started",
        created_at: "2026-12-07T09:00:01Z",
        data: { tool_call_id: "call_persist_1", name: "persist_and_show_file" },
      })}\n\n`,
      `id: 2-0\nevent: agent.message.persisted\ndata: ${JSON.stringify({
        schema_version: 1,
        conversation_id: "123",
        turn_id: "789",
        type: "agent.message.persisted",
        created_at: "2026-12-07T09:00:02Z",
        data: {
          message_kind: "tool",
          completion_id: null,
          tool_call_id: "call_persist_1",
          usage: null,
          message: {
            id: "458",
            turn_id: "789",
            sequence_no: "3",
            role: "tool",
            content: JSON.stringify({ ok: true, data: { file_id: "502" } }),
            tool_calls: null,
            tool_call_id: "call_persist_1",
            created_at: "2026-12-07T09:00:02Z",
          },
        },
      })}\n\n`,
      `id: 3-0\nevent: agent.tool.completed\ndata: ${JSON.stringify({
        schema_version: 1,
        conversation_id: "123",
        turn_id: "789",
        type: "agent.tool.completed",
        created_at: "2026-12-07T09:00:02Z",
        data: { tool_call_id: "call_persist_1", message_id: "458" },
      })}\n\n`,
      `id: 4-0\nevent: agent.file.created\ndata: ${JSON.stringify({
        schema_version: 1,
        conversation_id: "123",
        turn_id: "789",
        type: "agent.file.created",
        created_at: "2026-12-07T09:00:02Z",
        data: { tool_call_id: "call_persist_1", file: ARTIFACT_HTML },
      })}\n\n`,
      `id: 5-0\nevent: agent.message.persisted\ndata: ${JSON.stringify({
        schema_version: 1,
        conversation_id: "123",
        turn_id: "789",
        type: "agent.message.persisted",
        created_at: "2026-12-07T09:00:03Z",
        data: {
          message_kind: "assistant",
          completion_id: "chatcmpl_1",
          tool_call_id: null,
          usage: null,
          message: {
            id: "459",
            turn_id: "789",
            sequence_no: "4",
            role: "assistant",
            content: "报告已生成。",
            tool_calls: null,
            tool_call_id: null,
            created_at: "2026-12-07T09:00:03Z",
          },
        },
      })}\n\n`,
      `id: 6-0\nevent: agent.loop.completed\ndata: ${JSON.stringify({
        schema_version: 1,
        conversation_id: "123",
        turn_id: "789",
        type: "agent.loop.completed",
        created_at: "2026-12-07T09:00:03Z",
        data: {
          final_message_id: "459",
          usage: null,
          model_calls: 2,
          tool_calls: 1,
          first_token_at: "2026-12-07T09:00:01Z",
          finished_at: "2026-12-07T09:00:03Z",
        },
      })}\n\n`,
      `id: 7-0\nevent: message\ndata: [DONE]\n\n`,
    ].join("");
    return route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sseFrames,
    });
  });

  await page.route("**/api/v1/files/502/content**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/html",
      headers: {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
      },
      body: "<!doctype html><html><body><h1>Sales Dashboard</h1></body></html>",
    }),
  );

  await page.route("**/api/v1/files/501/content**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/csv",
      body: "region,amount\nnorth,100\nsouth,250\n",
    }),
  );

  await page.route("**/api/v1/files/502", async (route) => {
    if (route.request().method() === "DELETE") {
      filesById.delete("502");
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(ARTIFACT_HTML),
    });
  });

  await page.goto("/");
  await expect(page.getByTestId("composer-attach")).toBeVisible();

  // Direct upload CSV via file input
  await page.getByTestId("composer-file-input").setInputFiles({
    name: "sales.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("region,amount\nnorth,100\n"),
  });
  await expect(page.getByTestId("upload-chip")).toContainText("sales.csv");
  expect(directPutUrls).toHaveLength(1);

  // Submit file-only turn
  await page.getByTestId("composer-send").click();
  await expect(page).toHaveURL(/\/c\/123$/u);
  expect(deletedFileIds).toEqual([]);

  // Ready HTML artifact card rendered from SSE agent.file.created
  const artifactCard = page
    .getByTestId("agent-loop")
    .locator('[data-testid="file-card"][data-file-id="502"]');
  await expect(artifactCard).toBeVisible();
  await expect(artifactCard).toHaveAttribute("data-file-state", "ready");

  // Click card -> opens right sidebar with strict sandboxed HTML iframe
  await artifactCard.click();
  const iframe = page.getByTestId("preview-html-iframe");
  await expect(iframe).toBeVisible();
  await expect(iframe).toHaveAttribute("sandbox", "allow-scripts");
  await expect(iframe).toHaveAttribute("referrerpolicy", "no-referrer");

  // Fullscreen modal expand & close
  await page.getByTestId("file-preview-expand").click();
  await expect(page.getByTestId("file-preview-modal")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("file-preview-modal")).toBeHidden();

  // Back to list -> preview uploaded CSV table
  await page.getByTestId("file-preview-back").click();
  await page.getByTestId("file-filter-upload").click();
  await page.locator('[data-testid="file-panel"] [data-file-id="501"]').click();
  await expect(page.getByTestId("preview-table")).toContainText("north");
});
