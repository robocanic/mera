import { formatBytes } from "@/utils/format";

export type ToolIconKind =
  | "terminal"
  | "file-read"
  | "file-write"
  | "file-edit"
  | "folder-search"
  | "search"
  | "globe"
  | "wrench";

export interface ToolDetailSection {
  readonly label: string;
  readonly content: string;
  readonly tone?: "default" | "code" | "danger";
}

export interface ToolPresentation {
  readonly icon: ToolIconKind;
  readonly label: string;
  readonly target: string | null;
  readonly meta: string | null;
  readonly sections: readonly ToolDetailSection[];
}

type JsonRecord = Record<string, unknown>;

function parseJsonRecord(raw: string | null | undefined): JsonRecord | null {
  if (typeof raw !== "string" || raw.trim().length === 0) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (
      typeof parsed === "object" &&
      parsed !== null &&
      !Array.isArray(parsed)
    ) {
      return parsed as JsonRecord;
    }
  } catch {
    return null;
  }
  return null;
}

function asNonEmptyString(value: unknown): string | null {
  if (typeof value !== "string") {
    return null;
  }
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function asFiniteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function truncateLine(text: string, maxLength = 64): string {
  const firstLine =
    text
      .split(/\r?\n/u)
      .map((line) => line.trim())
      .find((line) => line.length > 0) ?? text.trim();
  if (firstLine.length <= maxLength) {
    return firstLine;
  }
  return `${firstLine.slice(0, maxLength - 1)}…`;
}

function formatDurationMs(ms: number): string {
  if (ms < 1000) {
    return `${Math.round(ms)}ms`;
  }
  return `${(ms / 1000).toFixed(1)}s`;
}

function formatUrlTarget(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    const path = parsed.pathname === "/" ? "" : parsed.pathname;
    return truncateLine(`${parsed.hostname}${path}`, 64);
  } catch {
    return truncateLine(rawUrl, 64);
  }
}

function prettyFormatRaw(raw: string): string {
  const trimmed = raw.trim();
  if (trimmed.length === 0) {
    return "";
  }
  try {
    const parsed: unknown = JSON.parse(trimmed);
    return JSON.stringify(parsed, null, 2);
  } catch {
    return raw;
  }
}

export interface ToolEnvelopeError {
  readonly code: string | null;
  readonly message: string | null;
}

export function extractToolEnvelopeError(
  resultText: string | null,
): ToolEnvelopeError | null {
  const record = parseJsonRecord(resultText);
  if (record === null || record.ok !== false) {
    return null;
  }
  const errorObj =
    typeof record.error === "object" &&
    record.error !== null &&
    !Array.isArray(record.error)
      ? (record.error as JsonRecord)
      : null;
  return {
    code: asNonEmptyString(errorObj?.code),
    message: asNonEmptyString(errorObj?.message),
  };
}

function extractResultData(resultText: string | null): {
  readonly ok: boolean | null;
  readonly data: JsonRecord | null;
  readonly errorDetails: JsonRecord | null;
} {
  const record = parseJsonRecord(resultText);
  if (record === null) {
    return { ok: null, data: null, errorDetails: null };
  }
  const ok = typeof record.ok === "boolean" ? record.ok : null;
  const data =
    typeof record.data === "object" &&
    record.data !== null &&
    !Array.isArray(record.data)
      ? (record.data as JsonRecord)
      : null;
  const errorObj =
    typeof record.error === "object" &&
    record.error !== null &&
    !Array.isArray(record.error)
      ? (record.error as JsonRecord)
      : null;
  const errorDetails =
    errorObj !== null &&
    typeof errorObj.details === "object" &&
    errorObj.details !== null &&
    !Array.isArray(errorObj.details)
      ? (errorObj.details as JsonRecord)
      : null;
  return { ok, data, errorDetails };
}

function buildBashPresentation(
  args: JsonRecord | null,
  resultText: string | null,
): ToolPresentation {
  const command = asNonEmptyString(args?.command);
  const { data, errorDetails } = extractResultData(resultText);
  const payload = data ?? errorDetails;

  const exitCode = asFiniteNumber(payload?.exit_code);
  const durationMs = asFiniteNumber(payload?.duration_ms);
  const stdout = typeof payload?.stdout === "string" ? payload.stdout : "";
  const stderr = typeof payload?.stderr === "string" ? payload.stderr : "";

  const metaParts: string[] = [];
  if (exitCode !== null && exitCode !== 0) {
    metaParts.push(`退出码 ${exitCode}`);
  }
  if (durationMs !== null) {
    metaParts.push(formatDurationMs(durationMs));
  }

  const sections: ToolDetailSection[] = [];
  if (command !== null) {
    sections.push({
      label: "命令",
      content: `$ ${command}`,
      tone: "code",
    });
  }
  if (stdout.trim().length > 0) {
    sections.push({
      label: "标准输出",
      content: stdout.trimEnd(),
      tone: "code",
    });
  }
  if (stderr.trim().length > 0) {
    sections.push({
      label: "错误输出",
      content: stderr.trimEnd(),
      tone: "danger",
    });
  }
  if (
    sections.length <= (command !== null ? 1 : 0) &&
    resultText !== null &&
    payload === null
  ) {
    sections.push({
      label: "结果",
      content: prettyFormatRaw(resultText),
      tone: "default",
    });
  }

  return {
    icon: "terminal",
    label: "运行命令",
    target: command !== null ? truncateLine(command, 64) : null,
    meta: metaParts.length > 0 ? metaParts.join(" · ") : null,
    sections,
  };
}

function buildReadFilePresentation(
  args: JsonRecord | null,
  resultText: string | null,
): ToolPresentation {
  const path = asNonEmptyString(args?.path);
  const { data } = extractResultData(resultText);
  const totalLines = asFiniteNumber(data?.total_lines);
  const startLine = asFiniteNumber(data?.start_line);
  const endLine = asFiniteNumber(data?.end_line);
  const content = typeof data?.content === "string" ? data.content : null;

  let meta: string | null = null;
  if (startLine !== null && endLine !== null && totalLines !== null) {
    meta =
      startLine === 1 && endLine >= totalLines
        ? `${totalLines} 行`
        : `L${startLine}–${endLine} / ${totalLines} 行`;
  } else if (totalLines !== null) {
    meta = `${totalLines} 行`;
  }

  const sections: ToolDetailSection[] = [];
  if (path !== null) {
    sections.push({ label: "路径", content: path, tone: "code" });
  }
  if (content !== null && content.length > 0) {
    sections.push({ label: "文件内容", content, tone: "code" });
  } else if (resultText !== null && data === null) {
    sections.push({
      label: "结果",
      content: prettyFormatRaw(resultText),
      tone: "default",
    });
  }

  return {
    icon: "file-read",
    label: "读取文件",
    target: path !== null ? truncateLine(path, 64) : null,
    meta,
    sections,
  };
}

function buildWriteFilePresentation(
  args: JsonRecord | null,
  resultText: string | null,
): ToolPresentation {
  const path = asNonEmptyString(args?.path);
  const content = typeof args?.content === "string" ? args.content : null;
  const { data } = extractResultData(resultText);
  const bytesWritten = asFiniteNumber(data?.bytes_written);

  const sections: ToolDetailSection[] = [];
  if (path !== null) {
    sections.push({ label: "路径", content: path, tone: "code" });
  }
  if (content !== null && content.length > 0) {
    sections.push({ label: "写入内容", content, tone: "code" });
  } else if (resultText !== null && data === null) {
    sections.push({
      label: "结果",
      content: prettyFormatRaw(resultText),
      tone: "default",
    });
  }

  return {
    icon: "file-write",
    label: "写入文件",
    target: path !== null ? truncateLine(path, 64) : null,
    meta: bytesWritten !== null ? formatBytes(bytesWritten) : null,
    sections,
  };
}

function buildEditFilePresentation(
  args: JsonRecord | null,
  resultText: string | null,
): ToolPresentation {
  const path = asNonEmptyString(args?.path);
  const oldStr = typeof args?.old_string === "string" ? args.old_string : null;
  const newStr = typeof args?.new_string === "string" ? args.new_string : null;
  const { data } = extractResultData(resultText);
  const replacements = asFiniteNumber(data?.replacements);

  const sections: ToolDetailSection[] = [];
  if (path !== null) {
    sections.push({ label: "路径", content: path, tone: "code" });
  }
  if (oldStr !== null && oldStr.length > 0) {
    sections.push({ label: "替换前", content: oldStr, tone: "code" });
  }
  if (newStr !== null) {
    sections.push({ label: "替换后", content: newStr, tone: "code" });
  }

  return {
    icon: "file-edit",
    label: "编辑文件",
    target: path !== null ? truncateLine(path, 64) : null,
    meta: replacements !== null ? `替换 ${replacements} 处` : null,
    sections,
  };
}

function buildSearchPresentation(
  kind: "glob" | "grep",
  args: JsonRecord | null,
  resultText: string | null,
): ToolPresentation {
  const pattern = asNonEmptyString(args?.pattern);
  const path = asNonEmptyString(args?.path);
  const { data } = extractResultData(resultText);
  const totalMatches = asFiniteNumber(data?.total_matches);
  const matches = Array.isArray(data?.matches) ? data.matches : null;

  const targetParts: string[] = [];
  if (pattern !== null) {
    targetParts.push(pattern);
  }
  if (path !== null) {
    targetParts.push(`in ${path}`);
  }

  const sections: ToolDetailSection[] = [];
  if (targetParts.length > 0) {
    sections.push({
      label: kind === "glob" ? "匹配模式" : "搜索条件",
      content: targetParts.join(" "),
      tone: "code",
    });
  }
  if (matches !== null && matches.length > 0) {
    const lines = matches.slice(0, 40).map((entry) => {
      if (typeof entry === "object" && entry !== null) {
        const rec = entry as JsonRecord;
        const entryPath = asNonEmptyString(rec.path) ?? "";
        const lineNo = asFiniteNumber(rec.line_number);
        const lineText = asNonEmptyString(rec.line);
        if (lineNo !== null && lineText !== null) {
          return `${entryPath}:${lineNo}  ${lineText}`;
        }
        return entryPath;
      }
      return String(entry);
    });
    sections.push({
      label: "匹配结果",
      content: lines.join("\n"),
      tone: "code",
    });
  } else if (resultText !== null && data === null) {
    sections.push({
      label: "结果",
      content: prettyFormatRaw(resultText),
      tone: "default",
    });
  }

  const count = totalMatches ?? matches?.length ?? null;
  return {
    icon: kind === "glob" ? "folder-search" : "search",
    label: kind === "glob" ? "查找文件" : "搜索内容",
    target:
      targetParts.length > 0 ? truncateLine(targetParts.join(" "), 64) : null,
    meta: count !== null ? `${count} 项匹配` : null,
    sections,
  };
}

function buildWebFetchPresentation(
  args: JsonRecord | null,
  resultText: string | null,
): ToolPresentation {
  const url = asNonEmptyString(args?.url);
  const { data } = extractResultData(resultText);
  const statusCode = asFiniteNumber(data?.status_code);
  const content =
    asNonEmptyString(data?.text) ??
    asNonEmptyString(data?.content) ??
    asNonEmptyString(data?.body);

  const sections: ToolDetailSection[] = [];
  if (url !== null) {
    sections.push({ label: "链接", content: url, tone: "code" });
  }
  if (content !== null) {
    sections.push({ label: "抓取内容", content, tone: "default" });
  } else if (resultText !== null) {
    sections.push({
      label: "结果",
      content: prettyFormatRaw(resultText),
      tone: "default",
    });
  }

  return {
    icon: "globe",
    label: "网页信息抓取",
    target: url !== null ? formatUrlTarget(url) : null,
    meta: statusCode !== null ? `HTTP ${statusCode}` : null,
    sections,
  };
}

export interface ToolPresentationInput {
  readonly name: string;
  readonly argumentsText: string;
  readonly result: string | null;
}

export type ToolPresenter = (
  args: JsonRecord | null,
  result: string | null,
  input: ToolPresentationInput,
) => ToolPresentation;

function buildFallbackPresentation(
  _args: JsonRecord | null,
  result: string | null,
  input: ToolPresentationInput,
): ToolPresentation {
  const sections: ToolDetailSection[] = [];
  if (input.argumentsText.trim().length > 0) {
    sections.push({
      label: "参数",
      content: prettyFormatRaw(input.argumentsText),
      tone: "code",
    });
  }
  if (result !== null && result.trim().length > 0) {
    sections.push({
      label: "结果",
      content: prettyFormatRaw(result),
      tone: "default",
    });
  }
  return {
    icon: "wrench",
    label: input.name || "工具调用",
    target: null,
    meta: null,
    sections,
  };
}

function buildMcpToolPresentation(
  args: JsonRecord | null,
  result: string | null,
  input: ToolPresentationInput,
): ToolPresentation {
  const base = buildFallbackPresentation(args, result, input);
  const parts = input.name.slice("mcp__".length).split("__").filter((p) => p.length > 0);
  const target =
    parts.length >= 2
      ? `${parts[0]}/${parts.slice(1).join("_")}`
      : (parts[0] ?? input.name);
  return {
    ...base,
    icon: "globe",
    label: "调用外部工具",
    target: truncateLine(target, 64),
  };
}

const exactToolPresenters = new Map<string, ToolPresenter>([
  ["bash", (args, result) => buildBashPresentation(args, result)],
  ["read_file", (args, result) => buildReadFilePresentation(args, result)],
  ["write_file", (args, result) => buildWriteFilePresentation(args, result)],
  ["edit_file", (args, result) => buildEditFilePresentation(args, result)],
  ["glob", (args, result) => buildSearchPresentation("glob", args, result)],
  ["grep", (args, result) => buildSearchPresentation("grep", args, result)],
  ["web_fetch", (args, result) => buildWebFetchPresentation(args, result)],
]);

const prefixToolPresenters: Array<{
  readonly prefix: string;
  readonly presenter: ToolPresenter;
}> = [{ prefix: "mcp__", presenter: buildMcpToolPresentation }];

export function registerToolPresenter(
  name: string,
  presenter: ToolPresenter,
): void {
  exactToolPresenters.set(name, presenter);
}

export function registerToolPrefixPresenter(
  prefix: string,
  presenter: ToolPresenter,
): void {
  const idx = prefixToolPresenters.findIndex((item) => item.prefix === prefix);
  if (idx >= 0) {
    prefixToolPresenters[idx] = { prefix, presenter };
  } else {
    prefixToolPresenters.push({ prefix, presenter });
  }
}

export function buildToolPresentation(
  input: ToolPresentationInput,
): ToolPresentation {
  const args = parseJsonRecord(input.argumentsText);
  const exact = exactToolPresenters.get(input.name);
  if (exact !== undefined) {
    return exact(args, input.result, input);
  }
  const matchedPrefix = prefixToolPresenters.find((entry) =>
    input.name.startsWith(entry.prefix),
  );
  if (matchedPrefix !== undefined) {
    return matchedPrefix.presenter(args, input.result, input);
  }
  return buildFallbackPresentation(args, input.result, input);
}
