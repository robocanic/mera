<script setup lang="ts">
import { computed, ref, useId, watch } from "vue";
import { Search } from "@lucide/vue";

import type { FileSummary } from "@/types";
import { formatLocalDateTime } from "@/utils/format";

import BinaryFallbackCard from "./BinaryFallbackCard.vue";
import {
  DEFAULT_MAX_PREVIEW_COLS,
  DEFAULT_MAX_PREVIEW_ROWS,
  DEFAULT_MAX_SEARCH_ROWS,
  type ParsedTable,
  type ParsedTableRow,
  detectNumericColumns,
  parseDelimitedTable,
} from "./csv-parser";
import { getPreviewUiState, patchPreviewUiState } from "./preview-cache";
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

const instanceId = useId();
const panelId = computed(() => `preview-table-panel-${instanceId}`);

const loadingWorkbook = ref(false);
const workbookError = ref(false);
const sheets = ref<readonly NamedSheet[]>([]);
const activeSheetIndex = ref(0);
const filterQuery = ref("");
const sheetTabRefs = ref<HTMLButtonElement[]>([]);

const hasMultiSheets = computed(
  () => props.mode === "xlsx" && sheets.value.length > 1,
);

function sheetTabId(index: number): string {
  return `preview-table-tab-${instanceId}-${index}`;
}

function restoreUiState(fileId: string): void {
  const saved = getPreviewUiState(fileId);
  activeSheetIndex.value = saved.tableSheetIndex ?? 0;
  filterQuery.value = saved.tableFilterQuery ?? "";
}

function formatCellValue(cell: unknown): string {
  if (cell === null || cell === undefined) {
    return "";
  }
  if (cell instanceof Date) {
    return formatLocalDateTime(cell);
  }
  if (typeof cell === "string") {
    return cell;
  }
  if (typeof cell === "number" || typeof cell === "boolean") {
    return String(cell);
  }
  return "";
}

function buildTableFromMatrix(
  rawRows: readonly (readonly unknown[])[],
): ParsedTable {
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
  const searchableSlice = rawRows.slice(1, DEFAULT_MAX_SEARCH_ROWS + 1);
  const allRows: ParsedTableRow[] = searchableSlice.map((row, idx) => ({
    rowNumber: idx + 1,
    cells: Array.from({ length: cappedCols }, (_, colIdx) =>
      formatCellValue(row[colIdx]),
    ),
  }));
  const rows = allRows.slice(0, DEFAULT_MAX_PREVIEW_ROWS).map((r) => r.cells);
  return {
    headers,
    rows,
    allRows,
    totalRows,
    totalCols,
    truncatedRows: totalRows > DEFAULT_MAX_PREVIEW_ROWS,
    truncatedCols: totalCols > DEFAULT_MAX_PREVIEW_COLS,
    droppedPartialTrailingRow: false,
  };
}

let parseGeneration = 0;

async function parseWorkbook(buffer: ArrayBuffer): Promise<void> {
  const gen = ++parseGeneration;
  loadingWorkbook.value = true;
  workbookError.value = false;
  sheets.value = [];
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
      name:
        item.sheet && item.sheet.trim().length > 0
          ? item.sheet
          : `Sheet ${idx + 1}`,
      table: buildTableFromMatrix(item.data),
    }));
    const savedIndex = getPreviewUiState(props.file.id).tableSheetIndex ?? 0;
    activeSheetIndex.value =
      savedIndex >= 0 && savedIndex < sheets.value.length ? savedIndex : 0;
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
  () => props.file.id,
  (fileId) => {
    restoreUiState(fileId);
  },
  { immediate: true },
);

watch(activeSheetIndex, (idx) => {
  patchPreviewUiState(props.file.id, { tableSheetIndex: idx });
});

watch(filterQuery, (query) => {
  patchPreviewUiState(props.file.id, { tableFilterQuery: query });
});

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
    truncatedBytes: props.truncatedBytes,
  });
});

const activeTable = computed<ParsedTable | null>(() => {
  if (props.mode === "csv") {
    return csvTable.value;
  }
  return sheets.value[activeSheetIndex.value]?.table ?? null;
});

const numericColumns = computed<readonly boolean[]>(() => {
  const table = activeTable.value;
  if (table === null) {
    return [];
  }
  return detectNumericColumns(table.headers, table.rows);
});

const matchedRows = computed<readonly ParsedTableRow[]>(() => {
  const table = activeTable.value;
  if (table === null) {
    return [];
  }
  const keyword = filterQuery.value.trim().toLowerCase();
  if (keyword.length === 0) {
    return table.allRows.slice(0, DEFAULT_MAX_PREVIEW_ROWS);
  }
  return table.allRows.filter((row) =>
    row.cells.some((cell) => cell.toLowerCase().includes(keyword)),
  );
});

const visibleRows = computed<readonly ParsedTableRow[]>(() =>
  matchedRows.value.slice(0, DEFAULT_MAX_PREVIEW_ROWS),
);

const isFiltering = computed(() => filterQuery.value.trim().length > 0);

function clearFilter(): void {
  filterQuery.value = "";
}

function handleSheetKeydown(event: KeyboardEvent, index: number): void {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
    return;
  }
  event.preventDefault();
  const total = sheets.value.length;
  if (total === 0) {
    return;
  }
  const delta = event.key === "ArrowRight" ? 1 : -1;
  const nextIdx = (index + delta + total) % total;
  activeSheetIndex.value = nextIdx;
  sheetTabRefs.value[nextIdx]?.focus();
}
</script>

<template>
  <div class="preview-table" data-testid="preview-table">
    <div
      v-if="loadingWorkbook"
      class="preview-skeleton"
      role="status"
      aria-label="正在解析电子表格"
    >
      <span class="visually-hidden">正在解析电子表格…</span>
      <span class="mera-skeleton mera-skeleton--line" style="width: 45%"></span>
      <span class="mera-skeleton mera-skeleton--line" style="width: 100%"></span>
      <span class="mera-skeleton mera-skeleton--line" style="width: 100%"></span>
      <span class="mera-skeleton mera-skeleton--line" style="width: 96%"></span>
      <span class="mera-skeleton mera-skeleton--line" style="width: 88%"></span>
    </div>

    <BinaryFallbackCard
      v-else-if="props.mode === 'xlsx' && workbookError"
      :file="props.file"
      :download-url="props.downloadUrl"
      notice="无法解析该电子表格文件，请直接下载查看。"
    />

    <template v-else-if="activeTable !== null">
      <div
        v-if="activeTable.headers.length > 0"
        class="preview-toolbar preview-table__toolbar"
      >
        <label class="preview-table__search-wrap">
          <Search :size="13" :stroke-width="1.9" aria-hidden="true" />
          <input
            v-model="filterQuery"
            type="search"
            class="preview-table__search"
            placeholder="筛选表格行…"
            aria-label="筛选表格行"
            data-testid="preview-table-search"
          />
        </label>
        <span class="preview-table__stats">
          {{ matchedRows.length }} / {{ activeTable.totalRows }} 行 ·
          {{ activeTable.totalCols }} 列
        </span>
      </div>

      <div
        v-if="
          props.truncatedBytes ||
          activeTable.truncatedRows ||
          activeTable.truncatedCols
        "
        class="preview-notice"
        role="status"
        data-testid="preview-table-truncated"
      >
        <span v-if="props.truncatedBytes">
          文件超过 1 MB，仅解析前 1 MB 完整行数据用于表格预览。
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

      <div
        v-else
        :id="hasMultiSheets ? panelId : undefined"
        :role="hasMultiSheets ? 'tabpanel' : undefined"
        :aria-labelledby="
          hasMultiSheets ? sheetTabId(activeSheetIndex) : undefined
        "
        class="preview-table__scroll"
      >
        <div
          v-if="isFiltering && visibleRows.length === 0"
          class="preview-table__empty-filter"
          role="status"
          data-testid="preview-table-empty-filter"
        >
          <p>未找到包含「{{ filterQuery.trim() }}」的表格行。</p>
          <button
            type="button"
            class="secondary-button"
            @click="clearFilter"
          >
            清空筛选
          </button>
        </div>
        <table v-else class="preview-table__grid">
          <thead>
            <tr>
              <th scope="col" class="preview-table__rownum" aria-label="行号">
                #
              </th>
              <th
                v-for="(header, colIdx) in activeTable.headers"
                :key="`h-${colIdx}-${header}`"
                scope="col"
                :class="{ 'preview-table__cell--num': numericColumns[colIdx] }"
              >
                {{ header }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in visibleRows"
              :key="row.rowNumber"
            >
              <td class="preview-table__rownum">{{ row.rowNumber }}</td>
              <td
                v-for="(cell, colIdx) in row.cells"
                :key="`${row.rowNumber}-${colIdx}`"
                :class="{ 'preview-table__cell--num': numericColumns[colIdx] }"
                :title="cell"
              >
                {{ cell }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div
        v-if="hasMultiSheets"
        class="preview-table__sheets"
        role="tablist"
        aria-label="工作表切换"
      >
        <button
          v-for="(sheet, idx) in sheets"
          :key="`${sheet.name}-${idx}`"
          :id="sheetTabId(idx)"
          ref="sheetTabRefs"
          type="button"
          role="tab"
          class="preview-table__sheet-tab"
          :class="{
            'preview-table__sheet-tab--active': idx === activeSheetIndex,
          }"
          :aria-selected="idx === activeSheetIndex"
          :tabindex="idx === activeSheetIndex ? 0 : -1"
          :aria-controls="panelId"
          @click="activeSheetIndex = idx"
          @keydown="handleSheetKeydown($event, idx)"
        >
          {{ sheet.name }}
        </button>
      </div>
    </template>
  </div>
</template>
