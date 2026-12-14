import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  type DirectPutRequest,
  type DirectPutResult,
  type DirectPutTransport,
  type FilesApi,
  configureBrowserApiAuthentication,
  fetchFilePreviewBuffer,
  fetchFilePreviewText,
  uploadFileDirect,
} from "@/api";
import {
  getCachedPreviewPayload,
  getPreviewUiState,
  patchPreviewUiState,
  setCachedPreviewPayload,
} from "@/components/preview/preview-cache";
import { resolveCodeError } from "@/errors";
import {
  createConversationStreamState,
  reduceStreamEvent,
  useFileStore,
  useWorkspaceSlotStore,
} from "@/stores";
import {
  parseAgentEventEnvelope,
  parseBootstrapResponse,
  parseFileListResponse,
  parseFileSummary,
  parseFileUploadInitResponse,
  parseFileUploadPartsResponse,
  parseRedisStreamId,
} from "@/types";

function loadPhase21Golden(name: string): Record<string, unknown> {
  const fullPath = resolve(process.cwd(), "..", "docs/contracts/phase2.1", name);
  return JSON.parse(readFileSync(fullPath, "utf-8")) as Record<string, unknown>;
}

describe("Phase 2.1 strict parsers, direct/multipart uploader, and file store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("validates all Phase 2.1 HTTP and SSE golden contracts with strict key checking", () => {
    const httpGolden = loadPhase21Golden("http-golden.json");
    const sseGolden = loadPhase21Golden("sse-golden.json");

    const bootstrap = parseBootstrapResponse({
      user: {
        id: "1",
        email: "dev@example.com",
        display_name: "Dev",
        role: "user",
      },
      csrf_token: "A".repeat(43),
      config: httpGolden.bootstrap_config,
    });
    expect(bootstrap.config.storage_enabled).toBe(true);
    expect(bootstrap.config.max_upload_bytes).toBe(536_870_912);

    const single = parseFileUploadInitResponse(httpGolden.upload_init_single_response);
    expect(single.mode).toBe("single");
    if (single.mode === "single") {
      expect(single.headers["Content-Type"]).toBe("text/csv");
    }

    const multipart = parseFileUploadInitResponse(
      httpGolden.upload_init_multipart_response,
    );
    expect(multipart.mode).toBe("multipart");
    if (multipart.mode === "multipart") {
      expect(multipart.part_count).toBe(3);
    }

    const parts = parseFileUploadPartsResponse(httpGolden.upload_parts_response);
    expect(parts.parts).toHaveLength(2);

    const upload = parseFileSummary(httpGolden.file_upload_response);
    expect(upload.sha256).toBeNull();
    expect(upload.etag).toBe('"d41d8cd98f00b204e9800998ecf8427e"');

    const artifact = parseFileSummary(httpGolden.file_artifact_summary);
    expect(artifact.tool_call_id).toBe("call_persist_1");

    const list = parseFileListResponse(httpGolden.file_list_response);
    expect(list.items).toHaveLength(1);

    const sse = parseAgentEventEnvelope(sseGolden.file_created);
    expect(sse.type).toBe("agent.file.created");
    if (sse.type === "agent.file.created") {
      expect(sse.data.tool_call_id).toBe("call_persist_1");
      expect(sse.data.file.id).toBe("502");
    }
  });

  it("uploads small file via single PUT and reports monotonic progress", async () => {
    const httpGolden = loadPhase21Golden("http-golden.json");
    const completedSummary = parseFileSummary(httpGolden.file_upload_response);
    const putCalls: DirectPutRequest[] = [];
    const progressValues: number[] = [];

    const client: FilesApi = {
      initFileUpload: vi.fn().mockResolvedValue(
        parseFileUploadInitResponse(httpGolden.upload_init_single_response),
      ),
      presignUploadParts: vi.fn(),
      completeFileUpload: vi.fn().mockResolvedValue(completedSummary),
      listConversationFiles: vi.fn(),
      getFile: vi.fn(),
      deleteFile: vi.fn().mockResolvedValue(undefined),
    };
    const transport: DirectPutTransport = {
      async put(req): Promise<DirectPutResult> {
        putCalls.push(req);
        req.onProgress?.(5, 10);
        req.onProgress?.(10, 10);
        return { status: 200, etag: '"etag-single"' };
      },
    };

    const file = new File(["0123456789"], "sales.csv", { type: "text/csv" });
    const result = await uploadFileDirect(file, client, {
      transport,
      onProgress: (percent) => progressValues.push(percent),
    });

    expect(result.id).toBe("501");
    expect(putCalls).toHaveLength(1);
    expect(putCalls[0]?.headers?.["Content-Type"]).toBe("text/csv");
    expect(progressValues[progressValues.length - 1]).toBe(100);
    expect(client.completeFileUpload).toHaveBeenCalledWith(
      "501",
      {},
      expect.any(AbortSignal),
    );
  });

  it("uploads large multipart file with File.slice, concurrency <= 3, retry, URL refresh, and ordered ETags", async () => {
    const httpGolden = loadPhase21Golden("http-golden.json");
    const completedSummary = parseFileSummary(httpGolden.file_upload_response);

    const client: FilesApi = {
      initFileUpload: vi.fn().mockResolvedValue({
        file_id: "503",
        mode: "multipart",
        part_size: 10,
        part_count: 4,
        parts: [
          { part_number: 1, upload_url: "https://oss.test/p1" },
          { part_number: 2, upload_url: "https://oss.test/p2" },
        ],
        expires_at: "2099-01-01T00:00:00Z",
      }),
      presignUploadParts: vi.fn().mockResolvedValue({
        file_id: "503",
        parts: [
          { part_number: 3, upload_url: "https://oss.test/p3" },
          { part_number: 4, upload_url: "https://oss.test/p4" },
        ],
        expires_at: "2099-01-01T01:00:00Z",
      }),
      completeFileUpload: vi.fn().mockResolvedValue(completedSummary),
      listConversationFiles: vi.fn(),
      getFile: vi.fn(),
      deleteFile: vi.fn().mockResolvedValue(undefined),
    };

    let inFlight = 0;
    let peakConcurrency = 0;
    let failedPart2Once = false;

    const transport: DirectPutTransport = {
      async put(req): Promise<DirectPutResult> {
        inFlight += 1;
        peakConcurrency = Math.max(peakConcurrency, inFlight);
        await Promise.resolve();
        try {
          if (req.url.endsWith("/p2") && !failedPart2Once) {
            failedPart2Once = true;
            throw new ApiError(503, "storage_unavailable", "transient", null);
          }
          req.onProgress?.(req.body.size, req.body.size);
          const partNo = req.url.slice(-1);
          return { status: 200, etag: `"etag-${partNo}"` };
        } finally {
          inFlight -= 1;
        }
      },
    };

    const bigFile = new File(["0123456789".repeat(4)], "demo.mp4", {
      type: "video/mp4",
    });
    const result = await uploadFileDirect(bigFile, client, {
      transport,
      maxConcurrency: 3,
      maxRetriesPerPart: 2,
      retryDelayMs: 0,
    });

    expect(result.id).toBe("501");
    expect(peakConcurrency).toBeLessThanOrEqual(3);
    expect(failedPart2Once).toBe(true);
    expect(client.presignUploadParts).toHaveBeenCalledOnce();
    expect(client.completeFileUpload).toHaveBeenCalledWith(
      "503",
      {
        parts: [
          { part_number: 1, etag: '"etag-1"' },
          { part_number: 2, etag: '"etag-2"' },
          { part_number: 3, etag: '"etag-3"' },
          { part_number: 4, etag: '"etag-4"' },
        ],
      },
      expect.any(AbortSignal),
    );
  });

  it("aborts active direct upload and calls deleteFile cleanup", async () => {
    const httpGolden = loadPhase21Golden("http-golden.json");
    const controller = new AbortController();
    const deleteFile = vi.fn().mockResolvedValue(undefined);

    const client: FilesApi = {
      initFileUpload: vi.fn().mockResolvedValue(
        parseFileUploadInitResponse(httpGolden.upload_init_single_response),
      ),
      presignUploadParts: vi.fn(),
      completeFileUpload: vi.fn(),
      listConversationFiles: vi.fn(),
      getFile: vi.fn(),
      deleteFile,
    };

    const transport: DirectPutTransport = {
      put(req): Promise<DirectPutResult> {
        return new Promise((_resolve, reject) => {
          req.signal?.addEventListener("abort", () => {
            reject(new ApiError(0, "request_aborted", "aborted", null));
          });
          controller.abort();
        });
      },
    };

    const file = new File(["abc"], "cancel.txt", { type: "text/plain" });
    await expect(
      uploadFileDirect(file, client, { transport, signal: controller.signal }),
    ).rejects.toThrow();

    expect(deleteFile).toHaveBeenCalledWith("501");
  });

  it("reduces agent.file.created, updates useFileStore, and maps file error catalog codes", () => {
    const sseGolden = loadPhase21Golden("sse-golden.json");
    const envelope = parseAgentEventEnvelope(sseGolden.file_created);
    const initial = createConversationStreamState("123", "789");
    const reduced = reduceStreamEvent(initial, {
      kind: "agent",
      eventId: parseRedisStreamId("1-0", "eventId"),
      data: envelope,
    });
    expect(reduced.changed).toBe(true);
    expect(reduced.effects).toHaveLength(1);
    expect(reduced.effects[0]?.type).toBe("file_created");

    const store = useFileStore();
    const slotStore = useWorkspaceSlotStore();
    if (envelope.type === "agent.file.created") {
      store.rememberSnapshot(envelope.data.file);
      slotStore.openFile(envelope.data.file.id);
      expect(slotStore.slotOpen).toBe(true);
      expect(slotStore.activeFileId).toBe("502");
      expect(store.getFileById("502")?.id).toBe("502");
      expect(store.filesForConversation("123")).toHaveLength(1);
    }

    for (const code of [
      "storage_disabled",
      "storage_unavailable",
      "storage_cors_etag_missing",
      "file_not_found",
      "file_too_large",
      "file_quota_exceeded",
      "file_upload_incomplete",
      "file_upload_expired",
    ]) {
      expect(resolveCodeError(code, "file_upload").message).not.toBe(
        "文件上传失败，请检查网络或存储配置后重试。",
      );
    }
  });

  it("evicts preview-cache on deleteFile/clearConversation, bounds UI state & file store LRU, and forwards server kind query", async () => {
    const store = useFileStore();
    const httpGolden = loadPhase21Golden("http-golden.json");
    const sample = parseFileSummary(httpGolden.file_artifact_summary);

    setCachedPreviewPayload(sample.id, sample.etag, "code", {
      kind: "text",
      text: "secret sku data",
      truncated: false,
    });
    patchPreviewUiState(sample.id, { tableFilterQuery: "防晒霜" });

    const fakeApi = {
      deleteFile: vi.fn().mockResolvedValue(undefined),
      listConversationFiles: vi.fn().mockResolvedValue({
        items: [sample],
        next_cursor: null,
      }),
    } as unknown as import("@/api").ApiClient;

    await store.loadForConversation("123", fakeApi, { kind: "artifact" });
    expect(fakeApi.listConversationFiles).toHaveBeenCalledWith("123", {
      limit: 50,
      kind: "artifact",
    });

    await store.deleteFile(sample.id, "123", fakeApi);
    expect(getCachedPreviewPayload(sample.id, sample.etag, "code")).toBeNull();
    expect(getPreviewUiState(sample.id)).toEqual({});

    // LRU cap for UI state (> 50 entries)
    for (let i = 1; i <= 55; i += 1) {
      patchPreviewUiState(String(1000 + i), { imageZoom: 1.5 });
    }
    expect(getPreviewUiState("1001")).toEqual({});
    expect(getPreviewUiState("1055").imageZoom).toBe(1.5);

    // LRU cap for useFileStore conversation buckets (> 10 conversations)
    for (let i = 1; i <= 12; i += 1) {
      store.upsertFile(String(2000 + i), {
        ...sample,
        id: String(3000 + i),
        conversation_id: String(2000 + i),
      });
    }
    expect(store.byConversation["2001"]).toBeUndefined();
    expect(store.byConversation["2012"]?.items).toHaveLength(1);
  });

  it("invalidates cached part URL on 403 clock-skew failure and does not delete file on completeFileUpload timeout", async () => {
    const httpGolden = loadPhase21Golden("http-golden.json");
    const completedSummary = parseFileSummary(httpGolden.file_upload_response);

    const presignUploadParts = vi.fn().mockResolvedValue({
      file_id: "504",
      parts: [{ part_number: 1, upload_url: "https://oss.test/p1-fresh" }],
      expires_at: "2099-01-01T02:00:00Z",
    });
    const client: FilesApi = {
      initFileUpload: vi.fn().mockResolvedValue({
        file_id: "504",
        mode: "multipart",
        part_size: 10,
        part_count: 1,
        parts: [{ part_number: 1, upload_url: "https://oss.test/p1-stale" }],
        expires_at: "2099-01-01T00:00:00Z",
      }),
      presignUploadParts,
      completeFileUpload: vi.fn().mockResolvedValue(completedSummary),
      listConversationFiles: vi.fn(),
      getFile: vi.fn(),
      deleteFile: vi.fn().mockResolvedValue(undefined),
    };

    const transport: DirectPutTransport = {
      async put(req): Promise<DirectPutResult> {
        if (req.url.endsWith("/p1-stale")) {
          throw new ApiError(403, "file_upload_incomplete", "RequestTimeTooSkewed", null);
        }
        return { status: 200, etag: '"etag-fresh"' };
      },
    };

    const res = await uploadFileDirect(new File(["0123456789"], "v.mp4", { type: "video/mp4" }), client, {
      transport,
      maxRetriesPerPart: 2,
      retryDelayMs: 0,
    });
    expect(res.id).toBe("501");
    expect(presignUploadParts).toHaveBeenCalledWith(
      "504",
      { part_numbers: [1] },
      expect.any(AbortSignal),
    );

    // completeFileUpload timeout must NOT trigger destructive deleteFile
    const deleteFileOnTimeout = vi.fn().mockResolvedValue(undefined);
    const timeoutClient: FilesApi = {
      initFileUpload: vi.fn().mockResolvedValue(
        parseFileUploadInitResponse(httpGolden.upload_init_single_response),
      ),
      presignUploadParts: vi.fn(),
      completeFileUpload: vi
        .fn()
        .mockRejectedValue(new ApiError(0, "request_timeout", "Timed out", null)),
      listConversationFiles: vi.fn(),
      getFile: vi.fn(),
      deleteFile: deleteFileOnTimeout,
    };
    const okTransport: DirectPutTransport = {
      async put(): Promise<DirectPutResult> {
        return { status: 200, etag: '"ok"' };
      },
    };
    await expect(
      uploadFileDirect(new File(["hello"], "big.mp4", { type: "video/mp4" }), timeoutClient, {
        transport: okTransport,
      }),
    ).rejects.toThrow("Timed out");
    expect(deleteFileOnTimeout).not.toHaveBeenCalled();
  });

  it("caps fetchFilePreviewText stream bytes when server ignores Range and invokes unauthorized handler on 401", async () => {
    const onUnauthorized = vi.fn().mockResolvedValue(undefined);
    configureBrowserApiAuthentication({
      getCsrfToken: () => null,
      onUnauthorized,
    });

    const originalFetch = globalThis.fetch;
    try {
      globalThis.fetch = vi.fn().mockResolvedValueOnce(
        new Response("0123456789abcdef", { status: 200 }),
      );
      const preview = await fetchFilePreviewText("502", {
        maxBytes: 10,
        fileSizeBytes: 16,
      });
      expect(preview.text).toBe("0123456789");
      expect(preview.truncated).toBe(true);

      globalThis.fetch = vi.fn().mockResolvedValueOnce(
        new Response("Unauthorized", { status: 401 }),
      );
      await expect(fetchFilePreviewText("502")).rejects.toBeInstanceOf(ApiError);
      expect(onUnauthorized).toHaveBeenCalledOnce();
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it("enforces timeout and external AbortSignal while reading preview body streams", async () => {
    const originalFetch = globalThis.fetch;
    try {
      // 1. Stalled text stream times out during body read
      let textStreamCancelled = false;
      const stalledStream = new ReadableStream<Uint8Array>({
        cancel() {
          textStreamCancelled = true;
        },
      });
      globalThis.fetch = vi.fn().mockResolvedValueOnce(
        new Response(stalledStream, { status: 200 }),
      );

      await expect(
        fetchFilePreviewText("503", { timeoutMs: 25 }),
      ).rejects.toMatchObject({
        code: "request_timeout",
      });
      expect(textStreamCancelled).toBe(true);

      // 2. External AbortSignal aborts an in-flight buffer body read
      const controller = new AbortController();
      let bufferCancelled = false;
      const stalledBufferStream = new ReadableStream<Uint8Array>({
        cancel() {
          bufferCancelled = true;
        },
      });
      globalThis.fetch = vi.fn().mockResolvedValueOnce(
        new Response(stalledBufferStream, { status: 200 }),
      );

      const pendingBuffer = fetchFilePreviewBuffer("504", {
        signal: controller.signal,
        timeoutMs: 5_000,
      });
      await Promise.resolve();
      controller.abort(new DOMException("Switched file", "AbortError"));

      await expect(pendingBuffer).rejects.toThrow();
      expect(bufferCancelled).toBe(true);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});
