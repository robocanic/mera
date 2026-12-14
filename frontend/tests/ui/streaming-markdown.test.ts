// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick, ref } from "vue";
import { describe, expect, it } from "vitest";

import AppMarkdown from "@/components/AppMarkdown.vue";

describe("AppMarkdown streaming and sanitization", () => {
  it("updates sanitized HTML reactively across streaming toggle and preserves safe external links", async () => {
    const content = ref("**Streaming safely**");
    const streaming = ref(false);
    const host = document.createElement("div");
    document.body.appendChild(host);

    const app = createApp(
      defineComponent({
        setup() {
          return () =>
            h(AppMarkdown, {
              content: content.value,
              streaming: streaming.value,
            });
        },
      }),
    );
    app.mount(host);
    await nextTick();
    expect(host.innerHTML).toContain("<strong>Streaming safely</strong>");

    streaming.value = true;
    content.value = "Check [docs](https://example.com) <script>alert(1)</script>";
    await nextTick();
    await new Promise((resolve) => setTimeout(resolve, 30));

    expect(host.innerHTML).toContain("app-markdown--streaming");
    expect(host.innerHTML).toContain('target="_blank"');
    expect(host.innerHTML).toContain('rel="noopener noreferrer"');
    expect(host.innerHTML).not.toContain("<script");

    app.unmount();
    host.remove();
  });
});
