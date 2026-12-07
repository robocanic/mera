<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Loader2 } from "@lucide/vue";

import type { FileSummary } from "@/types";

import BinaryFallbackCard from "./BinaryFallbackCard.vue";
import {
  DEFAULT_MAX_PREVIEW_COLS,
  DEFAULT_MAX_PREVIEW_ROWS,
  type ParsedTable,
  parseDelimitedTable,
} from "./csv-parser";
import { isTsvFile } from "./resolve-preview";

type NamedSheet = Readonly<{
  name: string;
  table: ParsedTable;
}>;

const props = defineProps<{
  file: FileSummary;
  mode: "csv" | "xlsx";
  text?: string | null;
  buffer?: ArrayBuffer | null;
  truncatedBytes?: boolean;
  downloadUrl: string;
}>();

const loadingWorkbook = ref(false);
const workbookError = ref(false);
const sheets = ref<readonly NamedSheet[]>([]);
const activeSheetIndex = ref(0);

function formatCellValue(cell: unknown): string {
  if (cell === null || cell === undefined) {
    return "";
  }
  if (cell instanceof Date) {
    return Number.isNaN(cell.getTime()) ? "" : cell.toISOString();
  }
  if (typeof cell === "string") {
    return cell;
  }
  if (typeof cell === "number" || typeof cell === "boolean") {
    return String(cell);
  }
  return "";
}

function buildTableFromMatrix(rawRows: readonly (readonly unknown[])[]): ParsedTable {
  const totalRows = Math.max(0, rawRows.length - 1);
  let totalCols = 0;
  for (const row of rawRows) {
    if (row.length > totalCols) {
      totalCols = row.length;
    }
  }
  const cappedCols = Math.min(totalCols, DEFAULT_MAX_PREVIEW_COLS);
  const rawHeader = rawRows[0] ?? [];
  const headers = Array.from({ length: cappedCols }, (_, idx) => {
    const label = formatCellValue(rawHeader[idx]).trim();
    return label.length > 0 ? label : `列 ${idx + 1}`;
  });
  const bodySlice = rawRows.slice(1, DEFAULT_MAX_PREVIEW_ROWS + 1);
  const rows = bodySlice.map((row) =>
    Array.from({ length: cappedCols }, (_, idx) => formatCellValue(row[idx])),
  );
  return {
    headers,
    rows,
    totalRows,
    totalCols,
    truncatedRows: totalRows > DEFAULT_MAX_PREVIEW_ROWS,
    truncatedCols: totalCols > DEFAULT_MAX_PREVIEW_COLS,
  };
}

let parseGeneration = 0;

async function parseWorkbook(buffer: ArrayBuffer): Promise<void> {
  const gen = ++parseGeneration;
  loadingWorkbook.value = true;
  workbookError.value = false;
  sheets.value = [];
  activeSheetIndex.value = 0;
  try {
    const mod = await import("read-excel-file/browser");
    const parsedSheets = await mod.default(buffer);
    if (gen !== parseGeneration) {
      return;
    }
    if (!Array.isArray(parsedSheets) || parsedSheets.length === 0) {
      workbookError.value = true;
      return;
    }
    sheets.value = parsedSheets.map((item, idx) => ({
      name: item.sheet && item.sheet.trim().length > 0 ? item.sheet : `Sheet ${idx + 1}`,
      table: buildTableFromMatrix(item.data),
    }));
  } catch {
    if (gen === parseGeneration) {
      workbookError.value = true;
    }
  } finally {
    if (gen === parseGeneration) {
      loadingWorkbook.value = false;
    }
  }
}

watch(
  () => [props.mode, props.buffer] as const,
  ([mode, buffer]) => {
    if (mode === "xlsx" && buffer !== null && buffer !== undefined) {
      void parseWorkbook(buffer);
    } else {
      parseGeneration += 1;
      loadingWorkbook.value = false;
      workbookError.value = false;
      sheets.value = [];
      activeSheetIndex.value = 0;
    }
  },
  { immediate: true },
);

const csvTable = computed<ParsedTable | null>(() => {
  if (props.mode !== "csv") {
    return null;
  }
  const delimiter = isTsvFile(props.file.mime_type, props.file.filename)
    ? "\t"
    : ",";
  return parseDelimitedTable(props.text ?? "", delimiter, {
    maxRows: DEFAULT_MAX_PREVIEW_ROWS,
    maxCols: DEFAULT_MAX_PREVIEW_COLS,
  });
});

const activeTable = computed<ParsedTable | null>(() => {
  if (props.mode === "csv") {
    return csvTable.value;
  }
  return sheets.value[activeSheetIndex.value]?.table ?? null;
});
</script>

<template>
  <div class="preview-table" data-testid="preview-table">
    <div v-if="loadingWorkbook" class="preview-loading" role="status">
      <Loader2 class="file-card__spinner" :size="18" :stroke-width="2" aria-hidden="true" />
      <span>正在解析电子表格…</span>
    </div>

    <BinaryFallbackCard
      v-else-if="props.mode === 'xlsx' && workbookError"
      :file="props.file"
      :download-url="props.downloadUrl"
      notice="无法解析该电子表格文件，请直接下载查看。"
    />

    <template v-else-if="activeTable !== null">
      <div
        v-if="props.mode === 'xlsx' && sheets.length > 1"
        class="preview-table__sheets"
        role="tablist"
        aria-label="工作表切换"
      >
        <button
          v-for="(sheet, idx) in sheets"
          :key="sheet.name"
          type="button"
          role="tab"
          class="preview-table__sheet-tab"
          :class="{ 'preview-table__sheet-tab--active': idx === activeSheetIndex }"
          :aria-selected="idx === activeSheetIndex"
          @click="activeSheetIndex = idx"
        >
          {{ sheet.name }}
        </button>
      </div>

      <div
        v-if="props.truncatedBytes || activeTable.truncatedRows || activeTable.truncatedCols"
        class="preview-notice"
        role="status"
        data-testid="preview-table-truncated"
      >
        <span v-if="props.truncatedBytes">
          文件超过 1 MB，仅解析前 1 MB 数据用于表格预览。
        </span>
        <span v-else>
          表格共 {{ activeTable.totalRows }} 行 × {{ activeTable.totalCols }} 列，当前仅展示前
          {{ DEFAULT_MAX_PREVIEW_ROWS }} 行 × {{ DEFAULT_MAX_PREVIEW_COLS }} 列。
        </span>
        <a :href="props.downloadUrl" :download="props.file.filename">下载完整表格</a>
      </div>

      <p v-if="activeTable.headers.length === 0" class="preview-empty">
        表格为空。
      </p>

      <div v-else class="preview-table__scroll">
        <table class="preview-table__grid">
          <thead>
            <tr>
              <th
                v-for="(header, colIdx) in activeTable.headers"
                :key="`h-${colIdx}-${header}`"
                scope="col"
              >
                {{ header }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, rowIdx) in activeTable.rows"
              :key="`r-${rowIdx}`"
            >
              <td
                v-for="(cell, colIdx) in row"
                :key="`c-${rowIdx}-${colIdx}`"
              >
                {{ cell }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
