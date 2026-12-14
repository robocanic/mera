import { markRaw, type Component } from "vue";

import type { WorkspaceDetailSlotItem } from "@/stores";

export type WorkspaceDetailKind = WorkspaceDetailSlotItem["kind"];

export interface SlotRendererDescriptor {
  readonly kind: WorkspaceDetailKind;
  readonly component: Component;
  readonly resolveTitle: (id: string) => string;
}

const DEFAULT_FALLBACK_TITLES: Readonly<Record<WorkspaceDetailKind, string>> = {
  file: "文件预览",
  todo: "任务清单",
  subagent: "子任务轨迹",
  task: "后台任务",
};

const registry = new Map<WorkspaceDetailKind, SlotRendererDescriptor>();

export function registerSlotRenderer(descriptor: SlotRendererDescriptor): void {
  registry.set(descriptor.kind, {
    ...descriptor,
    component: markRaw(descriptor.component),
  });
}

export function getSlotRenderer(
  kind: WorkspaceDetailKind,
): SlotRendererDescriptor | null {
  return registry.get(kind) ?? null;
}

export function resolveSlotDetailTitle(item: WorkspaceDetailSlotItem): string {
  const registered = registry.get(item.kind);
  if (registered !== undefined) {
    const resolved = registered.resolveTitle(item.id).trim();
    if (resolved.length > 0) {
      return resolved;
    }
  }
  return DEFAULT_FALLBACK_TITLES[item.kind];
}
