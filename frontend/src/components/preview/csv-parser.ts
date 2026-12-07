export type TableLimits = Readonly<{
  maxRows?: number;
  maxCols?: number;
}>;

export type ParsedTable = Readonly<{
  headers: readonly string[];
  rows: readonly (readonly string[])[];
  totalRows: number;
  totalCols: number;
  truncatedRows: boolean;
  truncatedCols: boolean;
}>;

export const DEFAULT_MAX_PREVIEW_ROWS = 500;
export const DEFAULT_MAX_PREVIEW_COLS = 50;

export function parseDelimitedTable(
  rawText: string,
  delimiter: "," | "\t" = ",",
  limits: TableLimits = {},
): ParsedTable {
  const maxRows = Math.max(1, limits.maxRows ?? DEFAULT_MAX_PREVIEW_ROWS);
  const maxCols = Math.max(1, limits.maxCols ?? DEFAULT_MAX_PREVIEW_COLS);
  const text = rawText.startsWith("\uFEFF") ? rawText.slice(1) : rawText;

  if (text.length === 0) {
    return {
      headers: [],
      rows: [],
      totalRows: 0,
      totalCols: 0,
      truncatedRows: false,
      truncatedCols: false,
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
    // Keep header row + up to maxRows data rows
    if (allRows.length < maxRows + 1) {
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

  if (currentField.length > 0 || currentRow.length > 0) {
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
  const normalizedRows = dataRows.map((row) =>
    Array.from({ length: colCount }, (_, index) => row[index] ?? ""),
  );

  return {
    headers: normalizedHeaders,
    rows: normalizedRows,
    totalRows: Math.max(0, totalRows - 1),
    totalCols,
    truncatedRows: Math.max(0, totalRows - 1) > maxRows,
    truncatedCols: totalCols > maxCols,
  };
}
