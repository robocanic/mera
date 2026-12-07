import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it, vi } from "vitest";

import AppFilePanel from "@/components/AppFilePanel.vue";
import BinaryFallbackCard from "@/components/preview/BinaryFallbackCard.vue";
import CodeTextPreview from "@/components/preview/CodeTextPreview.vue";
import { parseDelimitedTable } from "@/components/preview/csv-parser";
import HtmlSandboxPreview from "@/components/preview/HtmlSandboxPreview.vue";
import ImagePreview from "@/components/preview/ImagePreview.vue";
import MarkdownPreview from "@/components/preview/MarkdownPreview.vue";
import MediaPreview from "@/components/preview/MediaPreview.vue";
import PdfPreview from "@/components/preview/PdfPreview.vue";
import {
  isAudioFile,
  resolvePreviewKind,
} from "@/components/preview/resolve-preview";
import TablePreview from "@/components/preview/TablePreview.vue";
import type { FileSummary } from "@/types";

function makeFile(overrides: Partial<FileSummary> = {}): FileSummary {
  return {
    id: "502",
    conversation_id: "123",
    turn_id: "789",
    message_id: "458",
    tool_call_id: "call_persist_1",
    kind: "artifact",
    filename: "report.html",
    source_path: "outputs/report.html",
    mime_type: "text/html",
    size_bytes: 2048,
    etag: '"etag-502"',
    sha256: "fedcba9876543210".repeat(4),
    url: "https://cdn.example.com/files/report.html",
    content_url: "/api/v1/files/502/content",
    created_at: "2026-12-07T09:01:00Z",
    ...overrides,
  };
}

async function renderHtml(render: () => ReturnType<typeof h>): Promise<string> {
  const app = createSSRApp({ render });
  return await renderToString(app);
}

describe("Preview kind resolver and RFC 4180 CSV/TSV parser", () => {
  it("classifies all 9 file preview categories accurately and keeps .xls as binary", () => {
    expect(resolvePreviewKind("image/png", "chart.png")).toBe("image");
    expect(resolvePreviewKind("image/svg+xml", "diagram.svg")).toBe("image");
    expect(resolvePreviewKind("video/mp4", "demo.mp4")).toBe("media");
    expect(resolvePreviewKind("audio/mpeg", "voice.mp3")).toBe("media");
    expect(isAudioFile("audio/mpeg", "voice.mp3")).toBe(true);
    expect(isAudioFile("video/mp4", "demo.mp4")).toBe(false);
    expect(resolvePreviewKind("application/pdf", "spec.pdf")).toBe("pdf");
    expect(resolvePreviewKind("text/html", "report.html")).toBe("html");
    expect(resolvePreviewKind("text/markdown", "README.md")).toBe("markdown");
    expect(resolvePreviewKind("text/csv", "sales.csv")).toBe("csv");
    expect(resolvePreviewKind("text/tab-separated-values", "data.tsv")).toBe("csv");
    expect(
      resolvePreviewKind(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "budget.xlsx",
      ),
    ).toBe("xlsx");
    expect(resolvePreviewKind("application/vnd.ms-excel", "legacy.xls")).toBe(
      "binary",
    );
    expect(resolvePreviewKind("application/octet-stream", "legacy.xls")).toBe(
      "binary",
    );
    expect(resolvePreviewKind("application/json", "config.json")).toBe("code");
    expect(resolvePreviewKind("text/plain", "script.py")).toBe("code");
    expect(resolvePreviewKind("application/zip", "archive.zip")).toBe("binary");
  });

  it("parses RFC 4180 CSV with quoted commas, escaped quotes, multiline cells, and row/col caps", () => {
    const csv =
      '\uFEFFname,note,amount\r\n"Alice, A.","Line 1\n""quoted"" line 2",100\r\nBob,Simple,250\r\n';
    const parsed = parseDelimitedTable(csv, ",");
    expect(parsed.headers).toEqual(["name", "note", "amount"]);
    expect(parsed.rows).toEqual([
      ["Alice, A.", 'Line 1\n"quoted" line 2', "100"],
      ["Bob", "Simple", "250"],
    ]);
    expect(parsed.truncatedRows).toBe(false);
    expect(parsed.truncatedCols).toBe(false);

    const tsv = parseDelimitedTable("a\tb\n1\t2\n", "\t");
    expect(tsv.headers).toEqual(["a", "b"]);
    expect(tsv.rows).toEqual([["1", "2"]]);

    const wideAndTall = [
      Array.from({ length: 6 }, (_, i) => `c${i}`).join(","),
      ...Array.from({ length: 10 }, (_, r) =>
        Array.from({ length: 6 }, (_, c) => `${r}-${c}`).join(","),
      ),
    ].join("\n");
    const capped = parseDelimitedTable(wideAndTall, ",", {
      maxRows: 3,
      maxCols: 4,
    });
    expect(capped.headers).toHaveLength(4);
    expect(capped.rows).toHaveLength(3);
    expect(capped.totalRows).toBe(10);
    expect(capped.totalCols).toBe(6);
    expect(capped.truncatedRows).toBe(true);
    expect(capped.truncatedCols).toBe(true);
  });
});

describe("8 safe previewer components and AppFilePanel", () => {
  it("renders ImagePreview strictly via <img> even for SVG", async () => {
    const svgFile = makeFile({
      filename: "diagram.svg",
      mime_type: "image/svg+xml",
    });
    const html = await renderHtml(() =>
      h(ImagePreview, {
        file: svgFile,
        inlineUrl: "/api/v1/files/502/content",
      }),
    );
    expect(html).toContain("<img");
    expect(html).toContain('src="/api/v1/files/502/content"');
    expect(html).toContain('alt="diagram.svg"');
  });

  it("renders MediaPreview with native <video controls> and <audio controls>", async () => {
    const videoHtml = await renderHtml(() =>
      h(MediaPreview, {
        file: makeFile({ filename: "demo.mp4", mime_type: "video/mp4" }),
        inlineUrl: "/api/v1/files/502/content",
      }),
    );
    expect(videoHtml).toContain("<video");
    expect(videoHtml).toContain("controls");

    const audioHtml = await renderHtml(() =>
      h(MediaPreview, {
        file: makeFile({ filename: "clip.mp3", mime_type: "audio/mpeg" }),
        inlineUrl: "/api/v1/files/502/content",
      }),
    );
    expect(audioHtml).toContain("<audio");
    expect(audioHtml).toContain("controls");
  });

  it("renders HtmlSandboxPreview with strict sandbox='allow-scripts' and NO allow-same-origin", async () => {
    const html = await renderHtml(() =>
      h(HtmlSandboxPreview, {
        htmlText: "<!doctype html><html><body><h1>Dashboard</h1></body></html>",
        filename: "report.html",
      }),
    );
    expect(html).toContain('sandbox="allow-scripts"');
    expect(html).not.toContain("allow-same-origin");
    expect(html).not.toContain("allow-top-navigation");
    expect(html).not.toContain("allow-popups");
    expect(html).toContain('referrerpolicy="no-referrer"');
    expect(html).toContain("srcdoc=");
  });

  it("renders MarkdownPreview safely, CodeTextPreview JSON formatting + truncation, TablePreview CSV, PdfPreview, and BinaryFallbackCard", async () => {
    const mdHtml = await renderHtml(() =>
      h(MarkdownPreview, {
        text: "# Title\n\n<script>alert(1)</script>Safe body",
        downloadUrl: "/api/v1/files/502/content?disposition=attachment",
        filename: "notes.md",
      }),
    );
    expect(mdHtml).toContain("Safe body");
    expect(mdHtml).not.toContain("<script>");

    const jsonHtml = await renderHtml(() =>
      h(CodeTextPreview, {
        text: '{"a":1,"b":true}',
        mimeType: "application/json",
        filename: "data.json",
        truncated: false,
        downloadUrl: "/api/v1/files/502/content?disposition=attachment",
      }),
    );
    expect(jsonHtml).toContain("&quot;a&quot;: 1");

    const truncatedCodeHtml = await renderHtml(() =>
      h(CodeTextPreview, {
        text: "log line",
        mimeType: "text/plain",
        filename: "big.log",
        truncated: true,
        downloadUrl: "/api/v1/files/502/content?disposition=attachment",
      }),
    );
    expect(truncatedCodeHtml).toContain('data-testid="preview-truncated"');

    const csvHtml = await renderHtml(() =>
      h(TablePreview, {
        file: makeFile({ filename: "sales.csv", mime_type: "text/csv" }),
        mode: "csv",
        text: "region,total\nnorth,100\n",
        downloadUrl: "/api/v1/files/502/content?disposition=attachment",
      }),
    );
    expect(csvHtml).toContain("<table");
    expect(csvHtml).toContain("north");

    const pdfHtml = await renderHtml(() =>
      h(PdfPreview, {
        file: makeFile({ filename: "doc.pdf", mime_type: "application/pdf" }),
        inlineUrl: "/api/v1/files/502/content",
      }),
    );
    expect(pdfHtml).toContain('data-testid="preview-pdf-iframe"');
    expect(pdfHtml).toContain("在新标签页打开");

    const binaryHtml = await renderHtml(() =>
      h(BinaryFallbackCard, {
        file: makeFile({
          filename: "archive.zip",
          mime_type: "application/zip",
        }),
        downloadUrl: "/api/v1/files/502/content?disposition=attachment",
      }),
    );
    expect(binaryHtml).toContain("archive.zip");
    expect(binaryHtml).toContain("fedcba987654");
    expect(binaryHtml).toContain("下载文件");
  });

  it("renders AppFilePanel filter tabs and list view cleanly", async () => {
    const file = makeFile();
    const listHtml = await renderHtml(() =>
      h(AppFilePanel, {
        files: [file],
        filteredFiles: [file],
        selectedFile: null,
        filterKind: "all",
        loading: false,
        hasMore: false,
        loadingMore: false,
        error: null,
        onDeleteFile: vi.fn().mockResolvedValue(undefined),
      }),
    );
    expect(listHtml).toContain('data-testid="file-filter-all"');
    expect(listHtml).toContain('data-testid="file-filter-artifact"');
    expect(listHtml).toContain('data-testid="file-filter-upload"');
    expect(listHtml).toContain("report.html");
  });
});
