import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AppFileCard from "@/components/AppFileCard.vue";
import AppToolCallCard from "@/components/AppToolCallCard.vue";
import { buildToolPresentation } from "@/components/tool-presentation";
import type { FileSummary } from "@/types";

const XLSX_ARTIFACT: FileSummary = {
  id: "601",
  conversation_id: "123",
  turn_id: "789",
  message_id: "458",
  tool_call_id: "call_1",
  kind: "artifact",
  filename: "618-margin.xlsx",
  source_path: "outputs/618-margin.xlsx",
  mime_type:
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  size_bytes: 2048,
  etag: '"etag-601"',
  sha256: "a".repeat(64),
  url: "https://cdn.example.com/files/618-margin.xlsx",
  content_url: "/api/v1/files/601/content",
  created_at: "2026-12-13T07:30:00Z",
};

describe("tool-presentation registry and upgraded tool/file card rendering", () => {
  it("formats bash, sandbox fs, search, web_fetch, and unknown tools into human-readable summaries and sections", () => {
    const bash = buildToolPresentation({
      name: "bash",
      argumentsText: JSON.stringify({ command: "python analyze_sku.py\necho done" }),
      result: JSON.stringify({
        ok: true,
        data: { exit_code: 0, stdout: "total=42\n", stderr: "", duration_ms: 85 },
      }),
    });
    expect(bash.icon).toBe("terminal");
    expect(bash.label).toBe("运行命令");
    expect(bash.target).toBe("python analyze_sku.py");
    expect(bash.meta).toBe("85ms");
    expect(bash.sections.map((s) => s.label)).toEqual(["命令", "标准输出"]);

    const write = buildToolPresentation({
      name: "write_file",
      argumentsText: JSON.stringify({ path: "hello_world.md", content: "# hi" }),
      result: JSON.stringify({
        ok: true,
        data: { path: "hello_world.md", bytes_written: 14 },
      }),
    });
    expect(write.icon).toBe("file-write");
    expect(write.label).toBe("写入文件");
    expect(write.target).toBe("hello_world.md");
    expect(write.meta).toBe("14 B");

    const read = buildToolPresentation({
      name: "read_file",
      argumentsText: JSON.stringify({ path: "data/sku.csv" }),
      result: JSON.stringify({
        ok: true,
        data: {
          path: "data/sku.csv",
          content: "a,b\n1,2\n",
          start_line: 1,
          end_line: 2,
          total_lines: 2,
        },
      }),
    });
    expect(read.icon).toBe("file-read");
    expect(read.meta).toBe("2 行");

    const edit = buildToolPresentation({
      name: "edit_file",
      argumentsText: JSON.stringify({
        path: "report.md",
        old_string: "foo",
        new_string: "bar",
      }),
      result: JSON.stringify({
        ok: true,
        data: { path: "report.md", replacements: 2 },
      }),
    });
    expect(edit.meta).toBe("替换 2 处");
    expect(edit.sections.map((s) => s.label)).toEqual(["路径", "替换前", "替换后"]);

    const grep = buildToolPresentation({
      name: "grep",
      argumentsText: JSON.stringify({ pattern: "GMV", path: "outputs" }),
      result: JSON.stringify({
        ok: true,
        data: {
          total_matches: 1,
          matches: [{ path: "outputs/a.md", line_number: 3, line: "GMV 100" }],
        },
      }),
    });
    expect(grep.target).toBe("GMV in outputs");
    expect(grep.meta).toBe("1 项匹配");

    const web = buildToolPresentation({
      name: "web_fetch",
      argumentsText: JSON.stringify({ url: "https://docs.example.com/pricing" }),
      result: JSON.stringify({
        ok: true,
        data: { status_code: 200, text: "Pricing details" },
      }),
    });
    expect(web.label).toBe("网页信息抓取");
    expect(web.target).toBe("docs.example.com/pricing");
    expect(web.meta).toBe("HTTP 200");

    const unknown = buildToolPresentation({
      name: "custom_erp_query",
      argumentsText: '{"sku":123}',
      result: '{"ok":true}',
    });
    expect(unknown.label).toBe("custom_erp_query");

    const mcpTool = buildToolPresentation({
      name: "mcp__tikhub__search_goods",
      argumentsText: '{"keyword":"防晒霜"}',
      result: '{"ok":true}',
    });
    expect(mcpTool.icon).toBe("globe");
    expect(mcpTool.label).toBe("调用外部工具");
    expect(mcpTool.target).toBe("tikhub/search_goods");
    expect(unknown.icon).toBe("wrench");
    expect(unknown.label).toBe("custom_erp_query");
    expect(unknown.sections[0]?.content).toContain('"sku": 123');
  });

  it("renders completed AppToolCallCard with quiet check mark instead of a visible status pill", async () => {
    const html = await renderToString(
      createSSRApp({
        render: () =>
          h(AppToolCallCard, {
            toolCallId: "call_bash_1",
            name: "bash",
            argumentsText: JSON.stringify({ command: "ls -la" }),
            result: JSON.stringify({
              ok: true,
              data: { exit_code: 0, stdout: "hello_world.md", stderr: "", duration_ms: 24 },
            }),
            status: "completed",
          }),
      }),
    );
    expect(html).toContain("运行命令");
    expect(html).toContain("ls -la");
    expect(html).toContain("24ms");
    expect(html).toContain("tool-card__done-mark");
    expect(html).not.toContain('class="tool-card__status"');
  });

  it("renders failed card styling when a completed tool returns an ok:false envelope", async () => {
    const html = await renderToString(
      createSSRApp({
        render: () =>
          h(AppToolCallCard, {
            toolCallId: "call_web_err_1",
            name: "web_fetch",
            argumentsText: JSON.stringify({ url: "https://blocked.example.com" }),
            result: JSON.stringify({
              ok: false,
              error: {
                code: "target_not_allowed",
                message: "Target host is not allowed.",
              },
            }),
            status: "completed",
          }),
      }),
    );
    expect(html).toContain("tool-card--failed");
    expect(html).toContain("失败");
    expect(html).toContain("该网页地址不在允许访问的范围内。");
    expect(html).not.toContain("tool-card__done-mark");
  });

  it("renders AppFileCard in card mode with semantic category icon and clean dot-separated metadata", async () => {
    const html = await renderToString(
      createSSRApp({
        render: () =>
          h(AppFileCard, {
            state: "ready",
            file: XLSX_ARTIFACT,
          }),
      }),
    );
    expect(html).toContain("file-card__icon--spreadsheet");
    expect(html).toContain("XLSX · 2.0 KB");
    expect(html).not.toContain("file-card__badge");
    expect(html).not.toContain("产物");
  });
});
