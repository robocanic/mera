import { createSSRApp, defineComponent, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AppModal from "@/components/AppModal.vue";
import AppOverviewBody from "@/components/AppOverviewBody.vue";
import AppOverviewPopover from "@/components/AppOverviewPopover.vue";
import AppWorkspaceSlot from "@/components/AppWorkspaceSlot.vue";
import { useFileStore, useWorkspaceSlotStore } from "@/stores";
import type { FileSummary } from "@/types";

const SAMPLE_FILE: FileSummary = {
  id: "502",
  conversation_id: "123",
  turn_id: "789",
  message_id: "458",
  tool_call_id: "call_persist_1",
  kind: "artifact",
  filename: "618-margin.xlsx",
  source_path: "outputs/618-margin.xlsx",
  mime_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  size_bytes: 18_432,
  etag: '"etag-502"',
  sha256: "a".repeat(64),
  url: "https://cdn.example.com/files/618-margin.xlsx",
  content_url: "/api/v1/files/502/content",
  created_at: "2026-12-10T06:00:00Z",
};

const ElDropdownStub = defineComponent({
  name: "ElDropdown",
  setup(_props, { slots }) {
    return () => h("div", slots.default?.());
  },
});

async function renderWithPinia(
  pinia: ReturnType<typeof createPinia>,
  render: () => ReturnType<typeof h>,
): Promise<string> {
  const app = createSSRApp({ render });
  app.use(pinia);
  app.component("ElDropdown", ElDropdownStub);
  return await renderToString(app);
}

describe("AppOverviewPopover, AppOverviewBody, AppWorkspaceSlot, and AppModal xl", () => {
  let pinia: ReturnType<typeof createPinia>;

  beforeEach(() => {
    pinia = createPinia();
    setActivePinia(pinia);
  });

  it("renders floating AppOverviewPopover cleanly without filter clutter when empty, and shows 3 tabs when mixed types exist", async () => {
    const emptyHtml = await renderWithPinia(pinia, () =>
      h(
        AppOverviewPopover,
        { open: true },
        {
          default: () =>
            h(AppOverviewBody, {
              files: [],
              filteredFiles: [],
              counts: { all: 0, artifact: 0, upload: 0 },
              filterKind: "all",
              loading: false,
              hasMore: false,
              loadingMore: false,
              error: null,
            }),
        },
      ),
    );
    expect(emptyHtml).toContain('data-testid="overview-popover"');
    expect(emptyHtml).toContain('data-testid="overview-pin"');
    expect(emptyHtml).not.toContain('data-testid="file-filter-all"');
    expect(emptyHtml).toContain("暂无文件");
    expect(emptyHtml).not.toContain("上传文件");

    const mixedHtml = await renderWithPinia(pinia, () =>
      h(
        AppOverviewPopover,
        { open: true },
        {
          default: () =>
            h(AppOverviewBody, {
              files: [SAMPLE_FILE],
              filteredFiles: [SAMPLE_FILE],
              counts: { all: 2, artifact: 1, upload: 1 },
              filterKind: "all",
              loading: false,
              hasMore: false,
              loadingMore: false,
              error: null,
            }),
        },
      ),
    );
    expect(mixedHtml).toContain('data-testid="file-filter-all"');
    expect(mixedHtml).toContain('data-testid="file-filter-artifact"');
    expect(mixedHtml).toContain('data-testid="file-filter-upload"');
    expect(mixedHtml).not.toContain('data-testid="file-filter-last"');
    expect(mixedHtml).toContain("file-card--row");
  });

  it("renders AppWorkspaceSlot Dock bar via slot-registry without file-domain props and gracefully handles unregistered kinds", async () => {
    const fileStore = useFileStore(pinia);
    const slot = useWorkspaceSlotStore(pinia);
    fileStore.upsertFile("123", SAMPLE_FILE);
    slot.setOverviewPinned(true);
    slot.openFile(SAMPLE_FILE.id);

    const html = await renderWithPinia(pinia, () =>
      h(AppWorkspaceSlot, {
        conversationId: "123",
        storageEnabled: true,
      }),
    );

    expect(html).toContain('data-testid="workspace-slot-dock-bar"');
    expect(html).toContain('data-testid="slot-dock-overview"');
    expect(html).toContain('data-testid="slot-dock-detail"');
    expect(html).toContain("618-margin.xlsx");
    expect(html).toContain('data-testid="file-preview-more"');

    // Unregistered future kind (e.g. todo) degrades cleanly without throwing
    slot.openSlot({ kind: "todo", id: "todo-1" });
    const todoHtml = await renderWithPinia(pinia, () =>
      h(AppWorkspaceSlot, {
        conversationId: "123",
        storageEnabled: false,
      }),
    );
    expect(todoHtml).toContain("任务清单");
  });

  it("renders AppModal with size='xl' and flush modifiers cleanly in SSR", async () => {
    const html = await renderWithPinia(pinia, () =>
      h(
        AppModal,
        {
          open: true,
          size: "xl",
          flush: true,
          titleId: "xl-title",
          testId: "xl-modal",
        },
        {
          default: () => h("h2", { id: "xl-title" }, "Fullscreen Preview"),
        },
      ),
    );
    expect(html).toContain("mera-dialog--xl");
    expect(html).toContain("mera-dialog--flush");
    expect(html).toContain("Fullscreen Preview");
  });
});
