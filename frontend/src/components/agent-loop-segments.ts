import { resolveCodeError } from "@/errors";
import type { FileSummary } from "@/types";

import type {
  MessageListAgentLoopItem,
  MessageListAssistantItem,
  MessageListToolEntry,
} from "./message-list-model";

export type AssistantSegment = Readonly<{
  kind: "assistant";
  key: string;
  item: MessageListAssistantItem;
}>;

export type ToolSegment = Readonly<{
  kind: "tools";
  key: string;
  tools: readonly MessageListToolEntry[];
}>;

export type FileCardSegment = Readonly<{
  kind: "file-card";
  key: string;
  state: "saving" | "ready" | "failed";
  file: FileSummary | null;
  filename: string | null;
  errorMessage: string | null;
}>;

export type FileCardGroupSegment = Readonly<{
  kind: "file-card-group";
  key: string;
  cards: readonly FileCardSegment[];
}>;

export type AgentLoopSegment =
  | AssistantSegment
  | ToolSegment
  | FileCardGroupSegment;

type PersistResultEnvelope = Readonly<{
  ok: boolean;
  fileId: string | null;
  errorCode: string | null;
}>;

type RawSegment = AssistantSegment | ToolSegment | FileCardSegment;

export function parsePersistTargetFilename(
  argumentsText: string,
): string | null {
  try {
    const parsed: unknown = JSON.parse(argumentsText);
    if (
      typeof parsed !== "object" ||
      parsed === null ||
      Array.isArray(parsed)
    ) {
      return null;
    }
    const record = parsed as Record<string, unknown>;
    if (
      typeof record.filename === "string" &&
      record.filename.trim().length > 0
    ) {
      return record.filename.trim();
    }
    if (typeof record.path === "string" && record.path.trim().length > 0) {
      const normalized = record.path.trim().replace(/\\/gu, "/");
      const parts = normalized.split("/").filter((part) => part.length > 0);
      return parts[parts.length - 1] ?? null;
    }
  } catch {
    return null;
  }
  return null;
}

export function parsePersistResultEnvelope(
  resultText: string | null,
): PersistResultEnvelope | null {
  if (resultText === null) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(resultText);
    if (
      typeof parsed !== "object" ||
      parsed === null ||
      Array.isArray(parsed)
    ) {
      return null;
    }
    const record = parsed as Record<string, unknown>;
    if (record.ok === true) {
      const data =
        typeof record.data === "object" && record.data !== null
          ? (record.data as Record<string, unknown>)
          : null;
      return {
        ok: true,
        fileId: typeof data?.file_id === "string" ? data.file_id : null,
        errorCode: null,
      };
    }
    if (record.ok === false) {
      const error =
        typeof record.error === "object" && record.error !== null
          ? (record.error as Record<string, unknown>)
          : null;
      return {
        ok: false,
        fileId: null,
        errorCode:
          typeof error?.code === "string"
            ? error.code
            : "tool_execution_failed",
      };
    }
  } catch {
    return null;
  }
  return null;
}

function buildPersistFileCardSegment(
  item: MessageListToolEntry,
  streaming: boolean,
  artifactsByToolCallId: ReadonlyMap<string, FileSummary>,
  artifactsById: ReadonlyMap<string, FileSummary>,
  renderedArtifactIds: Set<string>,
): FileCardSegment {
  const envelope = parsePersistResultEnvelope(item.result);
  const matchedArtifact =
    artifactsByToolCallId.get(item.toolCallId) ??
    (envelope?.fileId !== null && envelope?.fileId !== undefined
      ? artifactsById.get(envelope.fileId)
      : undefined) ??
    null;

  if (matchedArtifact !== null) {
    renderedArtifactIds.add(matchedArtifact.id);
    return {
      kind: "file-card",
      key: `file-card:${item.toolCallId}`,
      state: "ready",
      file: matchedArtifact,
      filename: matchedArtifact.filename,
      errorMessage: null,
    };
  }

  if (item.status === "failed" || (envelope !== null && !envelope.ok)) {
    const code =
      item.errorCode ?? envelope?.errorCode ?? "tool_execution_failed";
    return {
      kind: "file-card",
      key: `file-card:${item.toolCallId}`,
      state: "failed",
      file: null,
      filename: parsePersistTargetFilename(item.argumentsText),
      errorMessage: resolveCodeError(code, "tool_execution").message,
    };
  }

  if (
    streaming &&
    (item.status === "pending" ||
      item.status === "started" ||
      envelope === null)
  ) {
    return {
      kind: "file-card",
      key: `file-card:${item.toolCallId}`,
      state: "saving",
      file: null,
      filename: parsePersistTargetFilename(item.argumentsText),
      errorMessage: null,
    };
  }

  return {
    kind: "file-card",
    key: `file-card:${item.toolCallId}`,
    state: "failed",
    file: null,
    filename: parsePersistTargetFilename(item.argumentsText),
    errorMessage: "文件已删除或不可用",
  };
}

function groupConsecutiveFileCards(
  rawSegments: readonly RawSegment[],
): readonly AgentLoopSegment[] {
  const grouped: AgentLoopSegment[] = [];
  let pendingCards: FileCardSegment[] = [];

  function flushCards(): void {
    const first = pendingCards[0];
    if (first === undefined) {
      return;
    }
    grouped.push({
      kind: "file-card-group",
      key: `file-group:${first.key}`,
      cards: pendingCards,
    });
    pendingCards = [];
  }

  for (const segment of rawSegments) {
    if (segment.kind === "file-card") {
      pendingCards.push(segment);
    } else {
      flushCards();
      grouped.push(segment);
    }
  }
  flushCards();
  return grouped;
}

export interface AgentSegmentBuildContext {
  readonly streaming: boolean;
  readonly artifactsByToolCallId: ReadonlyMap<string, FileSummary>;
  readonly artifactsById: ReadonlyMap<string, FileSummary>;
  readonly renderedArtifactIds: Set<string>;
}

export interface AgentSegmentMatcher {
  readonly id: string;
  readonly matchTool: (tool: MessageListToolEntry) => boolean;
  readonly buildSegment: (
    tool: MessageListToolEntry,
    context: AgentSegmentBuildContext,
  ) => RawSegment;
}

const segmentMatchers: AgentSegmentMatcher[] = [
  {
    id: "persist_and_show_file",
    matchTool: (tool) => tool.name === "persist_and_show_file",
    buildSegment: (tool, ctx) =>
      buildPersistFileCardSegment(
        tool,
        ctx.streaming,
        ctx.artifactsByToolCallId,
        ctx.artifactsById,
        ctx.renderedArtifactIds,
      ),
  },
];

export function registerAgentSegmentMatcher(
  matcher: AgentSegmentMatcher,
): void {
  const idx = segmentMatchers.findIndex((item) => item.id === matcher.id);
  if (idx >= 0) {
    segmentMatchers[idx] = matcher;
  } else {
    segmentMatchers.push(matcher);
  }
}

export function buildAgentLoopSegments(input: {
  readonly items: readonly MessageListAgentLoopItem[];
  readonly artifacts: readonly FileSummary[];
  readonly streaming: boolean;
}): readonly AgentLoopSegment[] {
  const rawSegments: RawSegment[] = [];
  let pendingTools: MessageListToolEntry[] = [];
  const artifactsByToolCallId = new Map<string, FileSummary>();
  const artifactsById = new Map<string, FileSummary>();

  for (const artifact of input.artifacts) {
    artifactsById.set(artifact.id, artifact);
    if (artifact.tool_call_id !== null) {
      artifactsByToolCallId.set(artifact.tool_call_id, artifact);
    }
  }

  const renderedArtifactIds = new Set<string>();
  const context: AgentSegmentBuildContext = {
    streaming: input.streaming,
    artifactsByToolCallId,
    artifactsById,
    renderedArtifactIds,
  };

  function flushTools(): void {
    const first = pendingTools[0];
    if (first === undefined) {
      return;
    }
    rawSegments.push({
      kind: "tools",
      key: `tool-group:${first.toolCallId}`,
      tools: pendingTools,
    });
    pendingTools = [];
  }

  for (const item of input.items) {
    if (item.kind === "tool") {
      const matcher = segmentMatchers.find((candidate) =>
        candidate.matchTool(item),
      );
      if (matcher !== undefined) {
        flushTools();
        rawSegments.push(matcher.buildSegment(item, context));
        continue;
      }
      pendingTools.push(item);
      continue;
    }
    flushTools();
    rawSegments.push({ kind: "assistant", key: item.key, item });
  }
  flushTools();

  for (const artifact of input.artifacts) {
    if (renderedArtifactIds.has(artifact.id)) {
      continue;
    }
    rawSegments.push({
      kind: "file-card",
      key: `artifact:${artifact.id}`,
      state: "ready",
      file: artifact,
      filename: artifact.filename,
      errorMessage: null,
    });
  }

  return groupConsecutiveFileCards(rawSegments);
}

export function extractCopyableReplyText(
  items: readonly MessageListAgentLoopItem[],
): string {
  return items
    .filter(
      (item): item is MessageListAssistantItem =>
        item.kind === "assistant" && item.content.trim().length > 0,
    )
    .map((item) => item.content.trim())
    .join("\n\n");
}
