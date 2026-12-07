import {
  type EntityId,
  type FileListQuery,
  type FileListResponse,
  type FileSummary,
  type FileUploadCompletePart,
  type FileUploadCompleteRequest,
  type FileUploadInitRequest,
  type FileUploadInitResponse,
  type FileUploadPartsRequest,
  type FileUploadPartsResponse,
  parseFileListResponse,
  parseFileSummary,
  parseFileUploadInitResponse,
  parseFileUploadPartsResponse,
} from "@/types";

import {
  API_BASE_PATH,
  ApiError,
  type HttpClientCore,
  encodeEntityId,
} from "./client";

export type FilesApi = Readonly<{
  initFileUpload: (
    input: FileUploadInitRequest,
    signal?: AbortSignal,
  ) => Promise<FileUploadInitResponse>;
  presignUploadParts: (
    fileId: EntityId,
    input: FileUploadPartsRequest,
    signal?: AbortSignal,
  ) => Promise<FileUploadPartsResponse>;
  completeFileUpload: (
    fileId: EntityId,
    input?: FileUploadCompleteRequest,
    signal?: AbortSignal,
  ) => Promise<FileSummary>;
  listConversationFiles: (
    conversationId: EntityId,
    query?: FileListQuery,
    signal?: AbortSignal,
  ) => Promise<FileListResponse>;
  getFile: (fileId: EntityId, signal?: AbortSignal) => Promise<FileSummary>;
  deleteFile: (fileId: EntityId, signal?: AbortSignal) => Promise<void>;
}>;

export type DirectPutRequest = Readonly<{
  url: string;
  body: Blob;
  headers?: Readonly<Record<string, string>>;
  signal?: AbortSignal;
  onProgress?: (loaded: number, total: number) => void;
}>;

export type DirectPutResult = Readonly<{
  status: number;
  etag: string | null;
}>;

export interface DirectPutTransport {
  put(request: DirectPutRequest): Promise<DirectPutResult>;
}

export type DirectUploadOptions = Readonly<{
  client?: FilesApi;
  transport?: DirectPutTransport;
  signal?: AbortSignal;
  onProgress?: (percent: number, loaded: number, total: number) => void;
  onFileIdAssigned?: (fileId: EntityId) => void;
  maxConcurrency?: number;
  maxRetriesPerPart?: number;
  retryDelayMs?: number;
  refreshMarginMs?: number;
  nowMs?: () => number;
}>;

export type FilePreviewFetchOptions = Readonly<{
  maxBytes?: number;
  fileSizeBytes?: number;
  signal?: AbortSignal;
}>;

export type FilePreviewTextResult = Readonly<{
  text: string;
  truncated: boolean;
}>;

const DEFAULT_MAX_CONCURRENCY = 3;
const DEFAULT_MAX_RETRIES_PER_PART = 2;
const DEFAULT_RETRY_DELAY_MS = 150;
const DEFAULT_REFRESH_MARGIN_MS = 60_000;
const PRESIGN_BATCH_SIZE = 100;

export function createFilesApi(core: HttpClientCore): FilesApi {
  return {
    initFileUpload(
      input: FileUploadInitRequest,
      signal?: AbortSignal,
    ): Promise<FileUploadInitResponse> {
      return core.requestJson(
        "POST",
        "/files/uploads",
        parseFileUploadInitResponse,
        input,
        signal,
        201,
      );
    },
    presignUploadParts(
      fileId: EntityId,
      input: FileUploadPartsRequest,
      signal?: AbortSignal,
    ): Promise<FileUploadPartsResponse> {
      return core.requestJson(
        "POST",
        `/files/${encodeEntityId(fileId)}/upload-parts`,
        parseFileUploadPartsResponse,
        input,
        signal,
        200,
      );
    },
    completeFileUpload(
      fileId: EntityId,
      input: FileUploadCompleteRequest = {},
      signal?: AbortSignal,
    ): Promise<FileSummary> {
      return core.requestJson(
        "POST",
        `/files/${encodeEntityId(fileId)}/complete`,
        parseFileSummary,
        input,
        signal,
        200,
      );
    },
    listConversationFiles(
      conversationId: EntityId,
      query: FileListQuery = {},
      signal?: AbortSignal,
    ): Promise<FileListResponse> {
      return core.requestJson(
        "GET",
        `/conversations/${encodeEntityId(conversationId)}/files${buildFileListQuery(query)}`,
        parseFileListResponse,
        undefined,
        signal,
      );
    },
    getFile(fileId: EntityId, signal?: AbortSignal): Promise<FileSummary> {
      return core.requestJson(
        "GET",
        `/files/${encodeEntityId(fileId)}`,
        parseFileSummary,
        undefined,
        signal,
      );
    },
    deleteFile(fileId: EntityId, signal?: AbortSignal): Promise<void> {
      return core.requestVoid(
        "DELETE",
        `/files/${encodeEntityId(fileId)}`,
        signal,
        204,
        "protected",
      );
    },
  };
}

export function buildFileContentUrl(
  fileId: EntityId,
  disposition: "inline" | "attachment" = "inline",
): string {
  const base = `${API_BASE_PATH}/files/${encodeEntityId(fileId)}/content`;
  return disposition === "attachment" ? `${base}?disposition=attachment` : base;
}

export async function fetchFilePreviewText(
  fileId: EntityId,
  options: FilePreviewFetchOptions = {},
): Promise<FilePreviewTextResult> {
  const maxBytes = options.maxBytes ?? 1_048_576;
  const shouldTruncate =
    options.fileSizeBytes !== undefined && options.fileSizeBytes > maxBytes;
  const headers: Record<string, string> = {};
  if (shouldTruncate) {
    headers.Range = `bytes=0-${maxBytes - 1}`;
  }
  const response = await fetch(buildFileContentUrl(fileId, "inline"), {
    method: "GET",
    credentials: "same-origin",
    headers,
    signal: options.signal,
  });
  if (!response.ok && response.status !== 206) {
    throw new ApiError(
      response.status,
      response.status === 404 ? "file_not_found" : "unexpected_http_error",
      `Failed to load file preview (${response.status}).`,
      null,
    );
  }
  return {
    text: await response.text(),
    truncated: shouldTruncate,
  };
}

export async function fetchFilePreviewBuffer(
  fileId: EntityId,
  options: Readonly<{ signal?: AbortSignal }> = {},
): Promise<ArrayBuffer> {
  const response = await fetch(buildFileContentUrl(fileId, "inline"), {
    method: "GET",
    credentials: "same-origin",
    signal: options.signal,
  });
  if (!response.ok && response.status !== 206) {
    throw new ApiError(
      response.status,
      response.status === 404 ? "file_not_found" : "unexpected_http_error",
      `Failed to load file preview (${response.status}).`,
      null,
    );
  }
  return await response.arrayBuffer();
}

export class BrowserDirectPutTransport implements DirectPutTransport {
  public put(request: DirectPutRequest): Promise<DirectPutResult> {
    return new Promise<DirectPutResult>((resolve, reject) => {
      if (request.signal?.aborted) {
        reject(new ApiError(0, "request_aborted", "Upload aborted.", null));
        return;
      }
      const xhr = new XMLHttpRequest();
      const cleanup = (): void => {
        request.signal?.removeEventListener("abort", onAbort);
      };
      const onAbort = (): void => {
        xhr.abort();
      };

      request.signal?.addEventListener("abort", onAbort, { once: true });

      xhr.upload.addEventListener("progress", (event: ProgressEvent) => {
        const total = event.lengthComputable ? event.total : request.body.size;
        request.onProgress?.(event.loaded, total);
      });

      xhr.addEventListener("load", () => {
        cleanup();
        if (xhr.status >= 200 && xhr.status < 300) {
          request.onProgress?.(request.body.size, request.body.size);
          const etag = xhr.getResponseHeader("ETag") ?? xhr.getResponseHeader("etag");
          resolve({
            status: xhr.status,
            etag: etag !== null && etag.trim().length > 0 ? etag.trim() : null,
          });
          return;
        }
        reject(
          new ApiError(
            xhr.status,
            xhr.status >= 500 ? "storage_unavailable" : "file_upload_incomplete",
            `Direct storage upload failed with HTTP ${xhr.status}.`,
            null,
          ),
        );
      });

      xhr.addEventListener("error", () => {
        cleanup();
        reject(
          new ApiError(
            0,
            "network_error",
            "Network error while uploading directly to object storage.",
            null,
          ),
        );
      });

      xhr.addEventListener("abort", () => {
        cleanup();
        reject(new ApiError(0, "request_aborted", "Upload aborted.", null));
      });

      xhr.addEventListener("timeout", () => {
        cleanup();
        reject(
          new ApiError(
            0,
            "request_timeout",
            "Direct storage upload timed out.",
            null,
          ),
        );
      });

      xhr.open("PUT", request.url, true);
      if (request.headers !== undefined) {
        for (const [key, value] of Object.entries(request.headers)) {
          xhr.setRequestHeader(key, value);
        }
      }
      xhr.send(request.body);
    });
  }
}

export const browserDirectPutTransport = new BrowserDirectPutTransport();

export async function uploadFileDirect(
  file: File,
  client: FilesApi,
  options: DirectUploadOptions = {},
): Promise<FileSummary> {
  const transport = options.transport ?? browserDirectPutTransport;
  const maxConcurrency = Math.max(
    1,
    options.maxConcurrency ?? DEFAULT_MAX_CONCURRENCY,
  );
  const maxRetriesPerPart = Math.max(
    0,
    options.maxRetriesPerPart ?? DEFAULT_MAX_RETRIES_PER_PART,
  );
  const retryDelayMs = Math.max(
    0,
    options.retryDelayMs ?? DEFAULT_RETRY_DELAY_MS,
  );
  const refreshMarginMs =
    options.refreshMarginMs ?? DEFAULT_REFRESH_MARGIN_MS;
  const nowMs = options.nowMs ?? (() => Date.now());

  const internalAbort = new AbortController();
  const externalSignal = options.signal;
  const forwardAbort = (): void => {
    internalAbort.abort(externalSignal?.reason);
  };
  if (externalSignal !== undefined) {
    if (externalSignal.aborted) {
      throw new ApiError(0, "request_aborted", "Upload aborted.", null);
    }
    externalSignal.addEventListener("abort", forwardAbort, { once: true });
  }

  let assignedFileId: EntityId | null = null;
  let lastPercent = 0;

  const reportProgress = (loaded: number, total: number): void => {
    const safeTotal = Math.max(total, file.size, 1);
    const boundedLoaded = Math.min(Math.max(loaded, 0), safeTotal);
    const computedPercent =
      file.size === 0
        ? 100
        : Math.min(100, Math.round((boundedLoaded / safeTotal) * 100));
    const monotonic = Math.max(lastPercent, computedPercent);
    lastPercent = monotonic;
    options.onProgress?.(monotonic, boundedLoaded, file.size);
  };

  try {
    const init = await client.initFileUpload(
      {
        filename: file.name || "file",
        size_bytes: file.size,
        content_type: file.type.length > 0 ? file.type : null,
      },
      internalAbort.signal,
    );
    assignedFileId = init.file_id;
    options.onFileIdAssigned?.(init.file_id);

    if (init.mode === "single") {
      await transport.put({
        url: init.upload_url,
        body: file,
        headers: init.headers,
        signal: internalAbort.signal,
        onProgress: (loaded, total) => reportProgress(loaded, total),
      });
      reportProgress(file.size, file.size);
      return await client.completeFileUpload(
        init.file_id,
        {},
        internalAbort.signal,
      );
    }

    // Multipart upload using File.slice (zero full-file ArrayBuffer in RAM)
    const partUrls = new Map<number, { url: string; expiresAtMs: number }>();
    const initialExpiresAtMs = Date.parse(init.expires_at);
    for (const part of init.parts) {
      partUrls.set(part.part_number, {
        url: part.upload_url,
        expiresAtMs: initialExpiresAtMs,
      });
    }
    const pendingParts = new Set<number>();
    for (let partNo = 1; partNo <= init.part_count; partNo += 1) {
      pendingParts.add(partNo);
    }
    const partLoaded = new Map<number, number>();
    const completedParts: FileUploadCompletePart[] = [];
    let nextPartToAssign = 1;
    let inFlightRefresh: Promise<void> | null = null;

    const recomputeMultipartProgress = (): void => {
      let sum = 0;
      for (const bytes of partLoaded.values()) {
        sum += bytes;
      }
      reportProgress(sum, file.size);
    };

    const isPartEntryValid = (
      entry: { url: string; expiresAtMs: number } | undefined,
    ): entry is { url: string; expiresAtMs: number } =>
      entry !== undefined &&
      (!Number.isFinite(entry.expiresAtMs) ||
        nowMs() < entry.expiresAtMs - refreshMarginMs);

    const ensurePartUrl = async (partNumber: number): Promise<string> => {
      while (true) {
        const cached = partUrls.get(partNumber);
        if (isPartEntryValid(cached)) {
          return cached.url;
        }
        if (inFlightRefresh !== null) {
          await inFlightRefresh;
          continue;
        }
        const batch: number[] = [partNumber];
        const sortedPending = [...pendingParts].sort((a, b) => a - b);
        for (const candidate of sortedPending) {
          if (batch.length >= PRESIGN_BATCH_SIZE) {
            break;
          }
          if (candidate === partNumber) {
            continue;
          }
          if (!isPartEntryValid(partUrls.get(candidate))) {
            batch.push(candidate);
          }
        }
        batch.sort((a, b) => a - b);
        inFlightRefresh = client
          .presignUploadParts(
            init.file_id,
            { part_numbers: batch },
            internalAbort.signal,
          )
          .then((refreshed) => {
            const refreshedExpiresAtMs = Date.parse(refreshed.expires_at);
            for (const target of refreshed.parts) {
              partUrls.set(target.part_number, {
                url: target.upload_url,
                expiresAtMs: refreshedExpiresAtMs,
              });
            }
          })
          .finally(() => {
            inFlightRefresh = null;
          });
        await inFlightRefresh;
        const resolved = partUrls.get(partNumber);
        if (resolved !== undefined) {
          return resolved.url;
        }
        throw new ApiError(
          0,
          "file_upload_incomplete",
          `Missing presigned URL for part ${partNumber}.`,
          null,
        );
      }
    };

    const sleepWithAbort = (ms: number): Promise<void> => {
      if (ms <= 0) {
        return Promise.resolve();
      }
      return new Promise<void>((resolve, reject) => {
        if (internalAbort.signal.aborted) {
          reject(new ApiError(0, "request_aborted", "Upload aborted.", null));
          return;
        }
        const timer = setTimeout(() => {
          internalAbort.signal.removeEventListener("abort", onAbort);
          resolve();
        }, ms);
        const onAbort = (): void => {
          clearTimeout(timer);
          reject(new ApiError(0, "request_aborted", "Upload aborted.", null));
        };
        internalAbort.signal.addEventListener("abort", onAbort, { once: true });
      });
    };

    const uploadPartWithRetry = async (partNumber: number): Promise<void> => {
      const start = (partNumber - 1) * init.part_size;
      const end = Math.min(start + init.part_size, file.size);
      const slice = file.slice(start, end);

      let attempt = 0;
      while (true) {
        if (internalAbort.signal.aborted) {
          throw new ApiError(0, "request_aborted", "Upload aborted.", null);
        }
        try {
          const url = await ensurePartUrl(partNumber);
          partLoaded.set(partNumber, 0);
          recomputeMultipartProgress();
          const result = await transport.put({
            url,
            body: slice,
            signal: internalAbort.signal,
            onProgress: (loaded) => {
              partLoaded.set(partNumber, Math.min(loaded, slice.size));
              recomputeMultipartProgress();
            },
          });
          if (result.etag === null) {
            throw new ApiError(
              0,
              "storage_cors_etag_missing",
              "Missing ETag header from storage response.",
              null,
            );
          }
          partLoaded.set(partNumber, slice.size);
          pendingParts.delete(partNumber);
          recomputeMultipartProgress();
          completedParts.push({ part_number: partNumber, etag: result.etag });
          return;
        } catch (error: unknown) {
          if (
            internalAbort.signal.aborted ||
            (error instanceof ApiError &&
              (error.code === "request_aborted" ||
                error.code === "storage_cors_etag_missing" ||
                error.code === "file_upload_expired")) ||
            attempt >= maxRetriesPerPart
          ) {
            throw error;
          }
          attempt += 1;
          partLoaded.set(partNumber, 0);
          recomputeMultipartProgress();
          await sleepWithAbort(Math.min(3_000, retryDelayMs * 2 ** (attempt - 1)));
        }
      }
    };

    const worker = async (): Promise<void> => {
      while (true) {
        if (internalAbort.signal.aborted) {
          throw new ApiError(0, "request_aborted", "Upload aborted.", null);
        }
        const current = nextPartToAssign;
        if (current > init.part_count) {
          return;
        }
        nextPartToAssign += 1;
        await uploadPartWithRetry(current);
      }
    };

    const workerCount = Math.min(maxConcurrency, init.part_count);
    const workers = Array.from({ length: workerCount }, () => worker());
    try {
      await Promise.all(workers);
    } catch (error: unknown) {
      internalAbort.abort(error);
      throw error;
    }

    completedParts.sort((a, b) => a.part_number - b.part_number);
    reportProgress(file.size, file.size);
    return await client.completeFileUpload(
      init.file_id,
      { parts: completedParts },
      internalAbort.signal,
    );
  } catch (error: unknown) {
    internalAbort.abort(error);
    if (assignedFileId !== null) {
      void client.deleteFile(assignedFileId).catch(() => undefined);
    }
    throw error;
  } finally {
    externalSignal?.removeEventListener("abort", forwardAbort);
  }
}

function buildFileListQuery(query: FileListQuery): string {
  const params = new URLSearchParams();
  if (query.kind !== undefined && query.kind !== "all") {
    params.set("kind", query.kind);
  }
  if (query.cursor !== undefined) {
    params.set("cursor", query.cursor);
  }
  if (query.limit !== undefined) {
    params.set("limit", String(query.limit));
  }
  const serialized = params.toString();
  return serialized.length === 0 ? "" : `?${serialized}`;
}
