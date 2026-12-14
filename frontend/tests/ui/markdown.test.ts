// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import { renderSafeMarkdown } from "@/components";

describe("AppMarkdown security boundary (real DOM + DOMPurify)", () => {
  it("renders Markdown while keeping raw model HTML inert", () => {
    const rendered = renderSafeMarkdown(
      "# Hello\n<script>alert('x')</script>\n<img src=x onerror=alert(1)>",
    );

    expect(rendered).toContain("<h1>Hello</h1>");
    expect(rendered).not.toContain("<script");
    expect(rendered).not.toContain("<img");
  });

  it("rejects dangerous URLs and preserves target=_blank and rel=noopener noreferrer after DOMPurify", () => {
    const rendered = renderSafeMarkdown(
      "[unsafe](javascript:alert(1)) [safe](https://example.com) [mail](mailto:hi@example.com)",
    );

    expect(rendered).not.toContain('href="javascript:');
    expect(rendered).toContain('href="https://example.com"');
    expect(rendered).toContain('target="_blank"');
    expect(rendered).toContain('rel="noopener noreferrer"');
    expect(rendered).toContain('href="mailto:hi@example.com"');
  });

  it("wraps markdown tables for horizontal overflow while preserving table markup", () => {
    const rendered = renderSafeMarkdown(
      "| SKU | GMV |\n| --- | --- |\n| A01 | 1200 |",
    );

    expect(rendered).toContain('class="app-markdown__table-wrap"');
    expect(rendered).toContain("<table>");
  });

  it("does not auto-linkify bare filenames like hello.md while still linking explicit protocol URLs", () => {
    const rendered = renderSafeMarkdown(
      "请你写一个 markdown 文件叫做 hello.md，也检查 report.py 与 run.sh，参考 https://example.com/docs",
    );

    expect(rendered).toContain("hello.md");
    expect(rendered).not.toContain("http://hello.md");
    expect(rendered).not.toContain("http://report.py");
    expect(rendered).not.toContain("http://run.sh");
    expect(rendered).toContain('href="https://example.com/docs"');
    expect(rendered).toContain('target="_blank"');
  });
});
