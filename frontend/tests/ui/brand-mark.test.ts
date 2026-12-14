import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AppBrandLockup from "@/components/AppBrandLockup.vue";
import AppBrandMark from "@/components/AppBrandMark.vue";

describe("AppBrandMark", () => {
  it("renders layered SVG groups with default static mood", async () => {
    const html = await renderToString(createSSRApp(() => h(AppBrandMark)));

    expect(html).toContain('data-mood="static"');
    expect(html).toContain("brand-emblem--md");
    expect(html).toContain("mera-whole");
    expect(html).toContain("mera-leaf-left");
    expect(html).toContain("mera-leaf-right");
    expect(html).toContain("mera-eyes");
    expect(html).toContain("mera-face");
    expect(html).not.toContain("brand-emblem__shadow");
  });

  it("applies mood, interactive hover class, and optional ground shadow", async () => {
    const html = await renderToString(
      createSSRApp(() =>
        h(AppBrandMark, {
          size: "lg",
          mood: "idle",
          interactive: true,
          showShadow: true,
        }),
      ),
    );

    expect(html).toContain('data-mood="idle"');
    expect(html).toContain("brand-emblem--lg");
    expect(html).toContain("brand-emblem--interactive");
    expect(html).toContain("brand-emblem__shadow");
  });

  it("generates distinct gradient IDs across multiple instances", async () => {
    const html = await renderToString(
      createSSRApp(() =>
        h("div", [
          h(AppBrandMark, { size: "xs", mood: "thinking" }),
          h(AppBrandMark, { size: "sm", mood: "error" }),
        ]),
      ),
    );

    const ids = [...html.matchAll(/<radialGradient id="([^"]+)"/g)].map((m) => m[1]);
    expect(ids).toHaveLength(2);
    expect(ids[0]).not.toBe(ids[1]);
    expect(html).toContain('data-mood="thinking"');
    expect(html).toContain('data-mood="error"');
  });
});

describe("AppBrandLockup", () => {
  it("renders native mascot paired with custom vector wordmark and accessible brand name", async () => {
    const html = await renderToString(
      createSSRApp(() =>
        h(AppBrandLockup, {
          size: "sm",
          headingTag: "h1",
        }),
      ),
    );

    expect(html).toContain("brand-lockup--sm");
    expect(html).toContain('data-mood="static"');
    expect(html).toContain("brand-emblem--sm");
    expect(html).toContain('<h1 class="brand-lockup__heading">');
    expect(html).toContain('class="brand-lockup__wordmark"');
    expect(html).toContain("brand-lockup__leaf-left");
    expect(html).toContain("brand-lockup__leaf-right");
    expect(html).toContain('<span class="visually-hidden">麦芽</span>');
  });

  it("propagates mood, size, interactive state, and unique wordmark gradient IDs", async () => {
    const html = await renderToString(
      createSSRApp(() =>
        h("div", [
          h(AppBrandLockup, {
            size: "md",
            mood: "thinking",
            interactive: true,
          }),
          h(AppBrandLockup, {
            size: "sm",
            mood: "idle",
          }),
        ]),
      ),
    );

    const ids = [...html.matchAll(/<linearGradient id="([^"]+-wm-ll)"/g)].map((m) => m[1]);
    expect(ids).toHaveLength(2);
    expect(ids[0]).not.toBe(ids[1]);
    expect(html).toContain("brand-lockup--md");
    expect(html).toContain("brand-lockup--interactive");
    expect(html).toContain('data-mood="thinking"');
    expect(html).toContain('<span class="brand-lockup__heading">');
  });
});
