export type TableLimits = Readonly<{
  maxRows?: number;
  maxCols?: number;
  maxSearchRows?: number;
  truncatedBytes?: boolean;
}>;

export type ParsedTableRow = Readonly<{
  rowNumber: number;
  cells: readonly string[];
}>;

export type ParsedTable = Readonly<{
  headers: readonly string[];
  rows: readonly (readonly string[])[];
  allRows: readonly ParsedTableRow[];
  totalRows: number;
  totalCols: number;
  truncatedRows: boolean;
  truncatedCols: boolean;
  droppedPartialTrailingRow: boolean;
}>;

export const DEFAULT_MAX_PREVIEW_ROWS = 500;
export const DEFAULT_MAX_PREVIEW_COLS = 50;
export const DEFAULT_MAX_SEARCH_ROWS = 5_000;

const NUMERIC_CELL_PATTERN =
  /^[+-]?(?:¥|\$|€|£)?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*%)?$/u;

export function detectNumericColumns(
  headers: readonly string[],
  rows: readonly (readonly string[])[],
): readonly boolean[] {
  return headers.map((_, colIdx) => {
    let nonEmpty = 0;
    let numeric = 0;
    for (const row of rows) {
      const value = (row[colIdx] ?? "").trim();
      if (value.length === 0 || value === "-" || value === "—" || value === "N/A") {
        continue;
      }
      nonEmpty += 1;
      if (NUMERIC_CELL_PATTERN.test(value)) {
        numeric += 1;
      }
    }
    return nonEmpty > 0 && numeric / nonEmpty >= 0.75;
  });
}

function stripIncompleteTrailingRow(rawText: string): {
  cleaned: string;
  dropped: boolean;
} {
  const lastNewline = rawText.lastIndexOf("\n");
  if (lastNewline === -1) {
    return { cleaned: rawText, dropped: false };
  }
  const trailing = rawText.slice(lastNewline + 1);
  if (trailing.length === 0) {
    return { cleaned: rawText, dropped: false };
  }
  return {
    cleaned: rawText.slice(0, lastNewline + 1),
    dropped: true,
  };
}

export function parseDelimitedTable(
  rawText: string,
  delimiter: "," | "\t" = ",",
  limits: TableLimits = {},
): ParsedTable {
  const maxRows = Math.max(1, limits.maxRows ?? DEFAULT_MAX_PREVIEW_ROWS);
  const maxCols = Math.max(1, limits.maxCols ?? DEFAULT_MAX_PREVIEW_COLS);
  const maxSearchRows = Math.max(
    maxRows,
    limits.maxSearchRows ?? DEFAULT_MAX_SEARCH_ROWS,
  );
  const withoutBom = rawText.startsWith("\uFEFF") ? rawText.slice(1) : rawText;

  let text = withoutBom;
  let droppedPartialTrailingRow = false;
  if (limits.truncatedBytes) {
    const stripped = stripIncompleteTrailingRow(withoutBom);
    text = stripped.cleaned;
    droppedPartialTrailingRow = stripped.dropped;
  }

  if (text.length === 0) {
    return {
      headers: [],
      rows: [],
      allRows: [],
      totalRows: 0,
      totalCols: 0,
      truncatedRows: false,
      truncatedCols: false,
      droppedPartialTrailingRow,
    };
  }

  const allRows: string[][] = [];
  let currentRow: string[] = [];
  let currentField = "";
  let inQuotes = false;
  let totalRows = 0;
  let totalCols = 0;

  const pushRow = (): void => {
    totalRows += 1;
    if (currentRow.length > totalCols) {
      totalCols = currentRow.length;
    }
    if (allRows.length < maxSearchRows + 1) {
      allRows.push(currentRow.slice(0, maxCols));
    }
    currentRow = [];
  };

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === undefined) {
      break;
    }

    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          currentField += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        currentField += ch;
      }
      continue;
    }

    if (ch === '"' && currentField.length === 0) {
      inQuotes = true;
      continue;
    }
    if (ch === delimiter) {
      currentRow.push(currentField);
      currentField = "";
      continue;
    }
    if (ch === "\r") {
      if (text[i + 1] === "\n") {
        i += 1;
      }
      currentRow.push(currentField);
      currentField = "";
      pushRow();
      continue;
    }
    if (ch === "\n") {
      currentRow.push(currentField);
      currentField = "";
      pushRow();
      continue;
    }
    currentField += ch;
  }

  if (inQuotes && limits.truncatedBytes) {
    droppedPartialTrailingRow = true;
  } else if (currentField.length > 0 || currentRow.length > 0) {
    currentRow.push(currentField);
    pushRow();
  }

  const rawHeader = allRows[0] ?? [];
  const dataRows = allRows.slice(1);
  const colCount = Math.min(
    maxCols,
    Math.max(
      rawHeader.length,
      ...dataRows.map((row) => row.length),
      0,
    ),
  );

  const normalizedHeaders = Array.from({ length: colCount }, (_, index) => {
    const value = rawHeader[index]?.trim() ?? "";
    return value.length > 0 ? value : `列 ${index + 1}`;
  });
  const normalizedIndexedRows: ParsedTableRow[] = dataRows.map((row, idx) => ({
    rowNumber: idx + 1,
    cells: Array.from({ length: colCount }, (_, index) => row[index] ?? ""),
  }));
  const normalizedRows = normalizedIndexedRows
    .slice(0, maxRows)
    .map((row) => row.cells);

  return {
    headers: normalizedHeaders,
    rows: normalizedRows,
    allRows: normalizedIndexedRows,
    totalRows: Math.max(0, totalRows - 1),
    totalCols,
    truncatedRows: Math.max(0, totalRows - 1) > maxRows,
    truncatedCols: totalCols > maxCols,
    droppedPartialTrailingRow,
  };
}
