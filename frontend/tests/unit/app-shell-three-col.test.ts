import { createSSRApp, defineComponent, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it } from "vitest";

import AppShell from "@/components/AppShell.vue";
import { useFileStore, useWorkspaceSlotStore } from "@/stores";
import type { FileSummary } from "@/types";

const ElDrawerStub = defineComponent({
  name: "ElDrawer",
  props: { modelValue: Boolean },
  setup(props, { slots }) {
    return () =>
      props.modelValue
        ? h("div", { class: "el-drawer-stub" }, slots.default?.())
        : null;
  },
});

const ElDropdownStub = defineComponent({
  name: "ElDropdown",
  setup(_props, { slots }) {
    return () => h("div", { class: "el-dropdown-stub" }, slots.default?.());
  },
});

const SAMPLE_FILE: FileSummary = {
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

async function renderShell(inspectorOpen: boolean): Promise<string> {
  const app = createSSRApp({
    render() {
      return h(
        AppShell,
        {
          mobileOpen: false,
          sidebarCollapsed: false,
          inspectorOpen,
        },
        {
          sidebar: () => h("div", "Sidebar"),
          header: () => h("div", "Header"),
          default: () => h("div", "Main"),
          inspector: () =>
            h("div", { "data-testid": "inspector-slot" }, "Inspector"),
        },
      );
    },
  });
  app.component("ElDrawer", ElDrawerStub);
  app.component("ElDropdown", ElDropdownStub);
  app.component("ElDropdownMenu", ElDropdownStub);
  app.component("ElDropdownItem", ElDropdownStub);
  return await renderToString(app);
}

describe("3-column collapsible AppShell and file inspector state", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("keeps right inspector collapsed with inert by default and opens cleanly with splitter when inspectorOpen=true", async () => {
    const collapsedHtml = await renderShell(false);
    expect(collapsedHtml).toContain("app-shell--has-inspector");
    expect(collapsedHtml).not.toContain("app-shell--inspector-open");
    expect(collapsedHtml).toContain("inert");

    const openHtml = await renderShell(true);
    expect(openHtml).toContain("app-shell--inspector-open");
    expect(openHtml).toContain('data-testid="inspector-slot"');
    expect(openHtml).toContain('data-testid="workspace-slot-splitter"');
  });

  it("opens generic right slot via useWorkspaceSlotStore and resets cleanly on conversation switch", () => {
    const fileStore = useFileStore();
    const slotStore = useWorkspaceSlotStore();
    expect(slotStore.slotOpen).toBe(false);

    fileStore.rememberSnapshot(SAMPLE_FILE);
    slotStore.openFile(SAMPLE_FILE.id);
    expect(slotStore.slotOpen).toBe(true);
    expect(slotStore.activeFileId).toBe("502");
    expect(fileStore.getFileById(slotStore.activeFileId)?.id).toBe("502");

    slotStore.syncConversation("999", true);
    expect(slotStore.slotOpen).toBe(false);
    expect(slotStore.activeFileId).toBeNull();
  });
});
