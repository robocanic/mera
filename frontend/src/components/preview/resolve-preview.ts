export type PreviewKind =
  | "image"
  | "media"
  | "markdown"
  | "code"
  | "csv"
  | "xlsx"
  | "html"
  | "pdf"
  | "binary";

const IMAGE_EXTENSIONS = new Set([
  "png",
  "jpg",
  "jpeg",
  "gif",
  "webp",
  "svg",
  "bmp",
  "ico",
  "avif",
]);

const VIDEO_EXTENSIONS = new Set(["mp4", "webm", "mov", "m4v", "ogv", "mkv"]);
const AUDIO_EXTENSIONS = new Set(["mp3", "wav", "ogg", "m4a", "flac", "aac", "opus"]);
const MARKDOWN_EXTENSIONS = new Set(["md", "markdown", "mdx"]);
const HTML_EXTENSIONS = new Set(["html", "htm"]);
const CSV_EXTENSIONS = new Set(["csv", "tsv"]);

const CODE_AND_TEXT_EXTENSIONS = new Set([
  "txt",
  "log",
  "json",
  "jsonl",
  "yaml",
  "yml",
  "toml",
  "ini",
  "cfg",
  "conf",
  "xml",
  "py",
  "ts",
  "tsx",
  "js",
  "jsx",
  "mjs",
  "cjs",
  "vue",
  "css",
  "scss",
  "less",
  "sh",
  "bash",
  "zsh",
  "sql",
  "go",
  "rs",
  "java",
  "kt",
  "c",
  "cc",
  "cpp",
  "h",
  "hpp",
  "rb",
  "php",
  "r",
  "dockerfile",
  "makefile",
  "env",
]);

const CODE_MIME_TYPES = new Set([
  "application/json",
  "application/ld+json",
  "application/xml",
  "application/javascript",
  "application/typescript",
  "application/x-javascript",
  "application/x-yaml",
  "application/yaml",
  "application/x-sh",
  "application/sql",
  "application/toml",
]);

function extractExtension(filename: string): string {
  const clean = filename.trim().toLowerCase();
  const base = clean.includes("/") ? clean.slice(clean.lastIndexOf("/") + 1) : clean;
  if (base === "dockerfile" || base === "makefile") {
    return base;
  }
  const dotIndex = base.lastIndexOf(".");
  if (dotIndex <= 0 || dotIndex === base.length - 1) {
    return "";
  }
  return base.slice(dotIndex + 1);
}

function normalizeMime(mimeType: string): string {
  const semi = mimeType.indexOf(";");
  const base = semi >= 0 ? mimeType.slice(0, semi) : mimeType;
  return base.trim().toLowerCase();
}

export function resolvePreviewKind(
  mimeType: string,
  filename: string,
): PreviewKind {
  const mime = normalizeMime(mimeType);
  const ext = extractExtension(filename);

  // Legacy .xls explicitly falls back to binary download (no SheetJS dependency)
  if (ext === "xls" || mime === "application/vnd.ms-excel") {
    return "binary";
  }

  if (mime.startsWith("image/") || IMAGE_EXTENSIONS.has(ext)) {
    return "image";
  }
  if (
    mime.startsWith("video/") ||
    mime.startsWith("audio/") ||
    VIDEO_EXTENSIONS.has(ext) ||
    AUDIO_EXTENSIONS.has(ext)
  ) {
    return "media";
  }
  if (mime === "application/pdf" || ext === "pdf") {
    return "pdf";
  }
  if (
    mime === "text/html" ||
    mime === "application/xhtml+xml" ||
    HTML_EXTENSIONS.has(ext)
  ) {
    return "html";
  }
  if (
    mime === "text/markdown" ||
    mime === "text/x-markdown" ||
    MARKDOWN_EXTENSIONS.has(ext)
  ) {
    return "markdown";
  }
  if (
    mime === "text/csv" ||
    mime === "text/tab-separated-values" ||
    CSV_EXTENSIONS.has(ext)
  ) {
    return "csv";
  }
  if (
    mime === "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" ||
    ext === "xlsx"
  ) {
    return "xlsx";
  }
  if (
    mime.startsWith("text/") ||
    CODE_MIME_TYPES.has(mime) ||
    CODE_AND_TEXT_EXTENSIONS.has(ext)
  ) {
    return "code";
  }
  return "binary";
}

export function isAudioFile(mimeType: string, filename: string): boolean {
  const mime = normalizeMime(mimeType);
  if (mime.startsWith("audio/")) {
    return true;
  }
  if (mime.startsWith("video/")) {
    return false;
  }
  return AUDIO_EXTENSIONS.has(extractExtension(filename));
}

export function isTsvFile(mimeType: string, filename: string): boolean {
  const mime = normalizeMime(mimeType);
  return (
    mime === "text/tab-separated-values" || extractExtension(filename) === "tsv"
  );
}

export type FileVisualCategory =
  | "spreadsheet"
  | "code"
  | "media"
  | "document"
  | "generic";

export function getFileExtensionLabel(filename: string): string {
  const ext = extractExtension(filename);
  if (ext.length > 0) {
    return ext.toUpperCase().slice(0, 8);
  }
  return "FILE";
}

export function resolveFileVisualCategory(
  mimeType: string,
  filename: string,
): FileVisualCategory {
  const kind = resolvePreviewKind(mimeType, filename);
  if (kind === "csv" || kind === "xlsx") {
    return "spreadsheet";
  }
  if (kind === "code" || kind === "html") {
    return "code";
  }
  if (kind === "image" || kind === "media") {
    return "media";
  }
  if (kind === "markdown" || kind === "pdf") {
    return "document";
  }
  return "generic";
}

export function isJsonFile(mimeType: string, filename: string): boolean {
  const mime = normalizeMime(mimeType);
  const ext = extractExtension(filename);
  return mime === "application/json" || mime === "application/ld+json" || ext === "json";
}
