import type { EntityId } from "@/types";

export type CachedPreviewPayload =
  | Readonly<{ kind: "text"; text: string; truncated: boolean }>
  | Readonly<{ kind: "buffer"; buffer: ArrayBuffer }>;

export type PreviewUiState = {
  tableSheetIndex?: number;
  tableFilterQuery?: string;
  imageZoom?: number;
  mediaCurrentTime?: number;
  htmlViewport?: "fluid" | "mobile";
  htmlPaper?: "light" | "dark";
  htmlShowSource?: boolean;
  mdShowSource?: boolean;
  codeWrap?: boolean;
};

const MAX_CACHE_ENTRIES = 6;
const MAX_UI_STATE_ENTRIES = 50;
const payloadCache = new Map<string, CachedPreviewPayload>();
const uiStateByFileId = new Map<EntityId, PreviewUiState>();

function makeCacheKey(fileId: EntityId, etag: string | null, kind: string): string {
  return `${fileId}:${etag ?? ""}:${kind}`;
}

export function getCachedPreviewPayload(
  fileId: EntityId,
  etag: string | null,
  kind: string,
): CachedPreviewPayload | null {
  const key = makeCacheKey(fileId, etag, kind);
  const existing = payloadCache.get(key);
  if (existing === undefined) {
    return null;
  }
  payloadCache.delete(key);
  payloadCache.set(key, existing);
  return existing;
}

export function setCachedPreviewPayload(
  fileId: EntityId,
  etag: string | null,
  kind: string,
  payload: CachedPreviewPayload,
): void {
  const key = makeCacheKey(fileId, etag, kind);
  payloadCache.delete(key);
  payloadCache.set(key, payload);
  while (payloadCache.size > MAX_CACHE_ENTRIES) {
    const oldest = payloadCache.keys().next().value;
    if (oldest !== undefined) {
      payloadCache.delete(oldest);
    } else {
      break;
    }
  }
}

export function getPreviewUiState(fileId: EntityId): PreviewUiState {
  const existing = uiStateByFileId.get(fileId);
  if (existing === undefined) {
    return {};
  }
  uiStateByFileId.delete(fileId);
  uiStateByFileId.set(fileId, existing);
  return existing;
}

export function patchPreviewUiState(
  fileId: EntityId,
  patch: Partial<PreviewUiState>,
): void {
  const current = uiStateByFileId.get(fileId) ?? {};
  uiStateByFileId.delete(fileId);
  uiStateByFileId.set(fileId, { ...current, ...patch });
  while (uiStateByFileId.size > MAX_UI_STATE_ENTRIES) {
    const oldest = uiStateByFileId.keys().next().value;
    if (oldest !== undefined) {
      uiStateByFileId.delete(oldest);
    } else {
      break;
    }
  }
}

export function clearPreviewCacheForFile(fileId: EntityId): void {
  uiStateByFileId.delete(fileId);
  for (const key of payloadCache.keys()) {
    if (key.startsWith(`${fileId}:`)) {
      payloadCache.delete(key);
    }
  }
}

export function clearAllPreviewCache(): void {
  payloadCache.clear();
  uiStateByFileId.clear();
}
