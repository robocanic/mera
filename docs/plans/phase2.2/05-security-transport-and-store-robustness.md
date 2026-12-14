# Phase 2.2 P05：安全边界、传输加固、缓存生命周期与 Store 并发稳健性 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一次性闭环前端安全漏洞（`DOMPurify` 外链剥离与测试绕过、HTML `srcdoc` 缺失 CSP）、内存/跨账号缓存泄露、切会话 `loadingMessages` 死锁、直传/预览传输超时与 `403` 重签缺陷，并提前落地入站宽容校验与非终态挂起兼容基础。

**Architecture:** 先修纯函数与安全边界（Markdown 清洗、HTML CSP 注入），再加固 Pinia Store 并发/缓存回收边界（`useTurnStore`、`useFileStore`、`preview-cache`、`useAuthLifecycle`），最后收口 `api/files.ts` 直传与预览传输及 `types/validation.ts` 入站兼容层，全程零 UI 破坏、纯前端闭环。

**Tech Stack:** TypeScript strict, Vue 3, Pinia, DOMPurify, Vitest (`happy-dom` for DOM sanitizer tests)

**Spec:** `docs/specs/phase2.2/SPEC.md` 及审查整改清单（P0-2/3/4/5、P1-4、P1-6 `last` 清理、P2-2 基础）

**Prerequisites / Frozen Inputs:**
- 前置：Phase 2.2 P01–P04 已完成；
- 冻结输入：不改动任何后端 API、数据库 Schema 或 SSE 协议（保留向后兼容）。

**Forbidden:**
- 不得降低 `tsconfig` strict 选项或引入 `any`；
- 不得向 `HtmlSandboxPreview` 添加 `allow-same-origin`；
- 生产代码不得增加测试后门。

## Global Constraints

- 严格遵守 `AGENTS.md` §4：所有外部 JSON / SSE 数据必须经运行时校验，严禁未清洗 `v-html`；
- 异步竞态测试必须使用可控 deferred promise / event 证明，禁止固定 `sleep`；
- 保留用户工作区既有改动，不清理无关文件。

## Review Focus

- `renderSafeMarkdown` 面对 `javascript:`、`data:text/html`、`<a href="https://a.com" onclick="alert(1)">` 时，在真实 DOM 环境下必须清除危险协议/属性且为合法 `https://` 保留 `target="_blank" rel="noopener noreferrer"`；
- `injectSandboxCsp` 面对无 `<head>` 片段、大写 `<HEAD>`、含 `<!DOCTYPE html>` 的 HTML 必须正确注入 CSP `<meta>` 而不破坏页面结构；
- 用户从会话 A 切到会话 B 再切回 A 时，即使 A 的 `listTurnMessages` 返回晚于 B，A 的 `loadingMessages` 仍必须复位为 `false`，且手动重试与 LRU 淘汰均正常；
- 分片上传遇到本地时钟慢于服务端导致 OSS 返回 `403` 时，必须驱逐旧预签名 URL 并重新向后端申请一次，而不是用同一过期 URL 死循环重试；
- `completeFileUpload` 因大视频后端合并耗时较长触发 `request_timeout` 时，严禁自动调用 `deleteFile` 误删文件；
- 后端灰度新增未知响应字段（如 `cache_read_tokens`）时，运行时解析不得抛 `ValidationError` 中断对话，但契约测试仍可开启严格模式捕获漂移。

---

### Task 1: 修复 `DOMPurify` 外链清洗并在真实 DOM 环境下验证 (`P0-2`)

**Files:**
- Modify: `frontend/package.json`（添加 devDependency `happy-dom`）
- Modify: `frontend/src/components/markdown.ts:1-36`
- Modify: `frontend/tests/ui/markdown.test.ts`

**Interfaces:**
- Produces (`frontend/src/components/markdown.ts`):
  - `renderSafeMarkdown(source: string): string`（模块级缓存单例 purifier，传入 `ADD_ATTR: ["target"]`，通过 `afterSanitizeAttributes` 仅对 `http:`/`https:`/`mailto:` 链接强制写入 `target="_blank"` 与 `rel="noopener noreferrer"`）

- [ ] **Step 1: 安装 `happy-dom` 并在 `frontend/tests/ui/markdown.test.ts` 顶部声明 `// @vitest-environment happy-dom`**
- [ ] **Step 2: 编写失败单测覆盖真实 DOM 清洗**
  - 测试用例 `preserves target=_blank and rel=noopener noreferrer on external links after DOMPurify`：断言 `renderSafeMarkdown("[文档](https://example.com)")` 包含 `target="_blank"` 与 `rel="noopener noreferrer"`；
  - 测试用例 `strips script tags, event handlers, and javascript: hrefs in real DOM`：断言 `<script>`、`onclick`、`javascript:alert(1)` 全部被清洗。
- [ ] **Step 3: 运行 `pnpm --dir frontend test tests/ui/markdown.test.ts` 确认第一个新用例在当前实现下 FAIL**
- [ ] **Step 4: 更新 `frontend/src/components/markdown.ts`**
  - 缓存 `cachedPurifier`（仅在 `typeof window !== "undefined"` 时初始化一次并注册 `afterSanitizeAttributes` 钩子）；
  - `sanitize` 选项补充 `ADD_ATTR: ["target"]`，保持 `FORBID_TAGS` 与 `FORBID_ATTR: ["style"]`。
- [ ] **Step 5: 重新运行 `pnpm --dir frontend test tests/ui/markdown.test.ts` 确认 PASS**

---

### Task 2: 为 `HtmlSandboxPreview` 的 `srcdoc` 注入严格 CSP `<meta>` (`P0-3`)

**Files:**
- Create: `frontend/src/components/preview/html-sandbox.ts`
- Modify: `frontend/src/components/preview/HtmlSandboxPreview.vue:160-183`
- Test: `frontend/tests/unit/file-previewers.test.ts`

**Interfaces:**
- Produces (`frontend/src/components/preview/html-sandbox.ts`):
  - `export const HTML_SANDBOX_CSP: string`（`"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;"`）
  - `export function injectSandboxCsp(htmlText: string): string`

- [ ] **Step 1: 在 `frontend/tests/unit/file-previewers.test.ts` 中编写 `injectSandboxCsp` 单测**
  - 覆盖：标准 `<html><head><title>x</title></head>...`、大写 `<HEAD>`、无 `<head>` 的纯片段 `<div>hello</div>`、带 `<!DOCTYPE html>` 的文档，断言均注入 `<meta http-equiv="Content-Security-Policy" ...>` 且位于原内容之前；
  - 验证渲染 `HtmlSandboxPreview` 时 `iframe` 仍为 `sandbox="allow-scripts"`（无 `allow-same-origin`）且 `srcdoc` 包含 CSP `<meta>`。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/unit/file-previewers.test.ts` 确认新用例 FAIL**
- [ ] **Step 3: 创建 `frontend/src/components/preview/html-sandbox.ts` 并在 `HtmlSandboxPreview.vue` 中用 `computed(() => injectSandboxCsp(props.htmlText))` 绑定 `:srcdoc`**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/unit/file-previewers.test.ts` 确认 PASS**

---

### Task 3: 修复 `useTurnStore.hydrateTurnMessages` 切会话死锁与 LRU 泄漏 (`P0-4`)

**Files:**
- Modify: `frontend/src/stores/turns.ts:25-35,113-141,259-355`
- Test: `frontend/tests/streaming/store.test.ts`

**Interfaces:**
- Internal state (`ConversationTurnsBucket`):
  - 新增 `pendingMessageRequests: number`（或严格在 `finally` 复位 `loadingMessages`，`loadingMessages` 反映 `pendingMessageRequests > 0`）
  - `hydrateTurnMessages` 仅以单桶 `expectedBucketVersion === currentBucket.requestVersion` 判定丢弃，不再因全局 `activeLoadGeneration` 变化提前跳出而不复位状态。

- [ ] **Step 1: 在 `frontend/tests/streaming/store.test.ts` 编写并发切会话回归测试**
  - 模拟会话 A `listTurns` 完成后在途 `listTurnMessages(A)` 挂起；此时切到会话 B 完成 `loadLatest(B)`；随后让 A 的 `listTurnMessages(A)` 返回（或失败）；
  - 断言：A 桶的 `loadingMessages === false`、`retryHydrateTurnMessages(A)` 不再被跳过，且再打开 10+ 新会话后 A 桶可被正常 LRU 淘汰。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/streaming/store.test.ts` 确认新用例 FAIL**
- [ ] **Step 3: 修改 `frontend/src/stores/turns.ts`**
  - 在 `hydrateTurnMessages` 中使用 `try ... finally` 保证无论早退还是异常都按单桶 `pendingMessageRequests` 准确递减并更新 `bucket.loadingMessages`；
  - 切会话不再误杀后台已完成的单桶消息回填（仍受 `bucket.requestVersion` 与 `clearAll` 保护）。
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/streaming/store.test.ts` 确认 PASS**

---

### Task 4: 加固 `preview-cache` 生命周期、`useFileStore` LRU/筛选与 `useAuthLifecycle` 清理 (`P0-5`、`P1-6`、`P2-2`)

**Files:**
- Modify: `frontend/src/components/preview/preview-cache.ts:1-79`
- Modify: `frontend/src/stores/files.ts:1-317`
- Modify: `frontend/src/composables/useAuthLifecycle.ts:47-62`
- Modify: `frontend/src/views/useConversationWorkspace.ts:130-169`（移除 `latestTurnId` 传给 `fileStore` 的死路径）
- Test: `frontend/tests/unit/file-types-and-store.test.ts`
- Test: `frontend/tests/auth/lifecycle.test.ts`

**Interfaces:**
- Produces (`preview-cache.ts`):
  - `PreviewUiState` 新增 `mediaCurrentTime?: number`
  - `MAX_UI_STATE_ENTRIES = 50`（对 `uiStateByFileId` 实施 LRU 淘汰）
  - `export function clearAllPreviewCache(): void`
- Produces (`useFileStore`):
  - `FileFilterKind = "all" | FileKind`（移除未使用的 `"last"` 死分支）
  - `FileFilterCounts = Readonly<{ all: number; artifact: number; upload: number }>`
  - `MAX_CACHED_FILE_CONVERSATIONS = 10`（会话桶 LRU 淘汰 + 同步清理对应 `snapshotsById`）
  - `loadForConversation(conversationId, client?, options?: { kind?: FileFilterKind })` 支持向后端透传 `kind` 查询参数；
  - `deleteFile` / `clearConversation` 调用 `clearPreviewCacheForFile`；`resetAll` 调用 `clearAllPreviewCache()`。

- [ ] **Step 1: 在 `file-types-and-store.test.ts` 与 `auth/lifecycle.test.ts` 编写失败测试**
  - 验证删文件、删会话与 `endSession()` 均清空对应/全部 `preview-cache`（含 `payloadCache` 与 `uiStateByFileId`）；
  - 验证 `uiStateByFileId` 超过 50 条与 `useFileStore` 超过 10 个会话桶时按 LRU 正确淘汰；
  - 验证 `FileFilterCounts` 仅含 `all`/`artifact`/`upload` 且 `loadForConversation` 可透传 `kind`。
- [ ] **Step 2: 运行目标测试确认 FAIL**
- [ ] **Step 3: 实现 `preview-cache.ts`、`stores/files.ts`、`useAuthLifecycle.ts` 及 `useConversationWorkspace.ts` 联动更新**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/unit/file-types-and-store.test.ts tests/auth/lifecycle.test.ts` 确认 PASS**

---

### Task 5: 加固直传与文件预览传输超时、`403` 过期 URL 驱逐重签与 `401` 闭环 (`P1-4`)

**Files:**
- Modify: `frontend/src/api/files.ts:49-315,506-602`
- Modify: `frontend/src/api/http.ts`（如需暴露预览 `401` 通知或 `core` 辅助）
- Test: `frontend/tests/unit/file-upload-and-cards.test.ts`

**Interfaces:**
- Produces (`frontend/src/api/files.ts`):
  - `DEFAULT_DIRECT_PUT_TIMEOUT_MS = 120_000`、`COMPLETE_UPLOAD_TIMEOUT_MS = 60_000`、`DEFAULT_PREVIEW_TIMEOUT_MS = 30_000`
  - `DirectPutRequest` 新增可选 `timeoutMs?: number`；`BrowserDirectPutTransport.put` 显式设置 `xhr.timeout = request.timeoutMs ?? DEFAULT_DIRECT_PUT_TIMEOUT_MS`；
  - `completeFileUpload` 通过 `core.requestJson(..., COMPLETE_UPLOAD_TIMEOUT_MS)` 使用长超时；`uploadFileDirect` 的 `catch` 中若 `completeFileUpload` 阶段抛出 `request_timeout`，不自动执行 `client.deleteFile(assignedFileId)`；
  - `uploadPartWithRetry` 遇到 `ApiError` 且 `status === 403` 时执行 `partUrls.delete(partNumber)` 后重试（触发重新预签名）；
  - `fetchFilePreviewText` / `fetchFilePreviewBuffer` 增加超时控制、`401` 触发 `notifyBrowserUnauthorized()`，且 `fetchFilePreviewText` 通过流式 `ReadableStream` 强制不超过 `maxBytes` 字节上限。

- [ ] **Step 1: 在 `frontend/tests/unit/file-upload-and-cards.test.ts` 编写失败测试**
  - 测试分片上传遇 `403` 时重新调用 `presignUploadParts` 并在第二次重试成功；
  - 测试 `completeFileUpload` 抛出 `request_timeout` 时不调用 `deleteFile`；
  - 测试 `fetchFilePreviewText` 遇到服务端忽略 `Range` 返回超过 `maxBytes` 正文时自动截断且标记 `truncated: true`，遇到 `401` 时触发未授权回调。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/unit/file-upload-and-cards.test.ts` 确认 FAIL**
- [ ] **Step 3: 实现 `frontend/src/api/files.ts` 与 `http.ts` 改造**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/unit/file-upload-and-cards.test.ts` 确认 PASS**

---

### Task 6: 入站宽容校验与 Turn/Stream 非终态挂起前向兼容 (`P2-2` 协议基础)

**Files:**
- Modify: `frontend/src/types/validation.ts:20-35`
- Modify: `frontend/src/types/api.ts`（`TurnStatus` 扩展兼容文档注释与 `assertOnlyKeys` 开关）
- Modify: `frontend/src/stores/conversation-stream.ts:183-208`
- Modify: `frontend/src/stores/stream-reducer.ts`（单调事件 ID 去重优化，避免长流 `O(N²)` 线性扫描）
- Test: `frontend/tests/streaming/contracts.test.ts`
- Test: `frontend/tests/streaming/reducer.test.ts`
- Test: `frontend/tests/streaming/store.test.ts`

**Interfaces:**
- Produces (`frontend/src/types/validation.ts`):
  - `export function setStrictKeyValidation(enabled: boolean): void`（默认 `false` 容忍后端灰度新增未知字段；契约测试套件可在 `beforeAll`/`afterAll` 显式开启 `true` 校验无漂移）
  - `assertOnlyKeys` 在非严格模式下直接 no-op，必填字段与所有已知字段的类型校验保持 100% 严格。
- Produces (`frontend/src/stores/conversation-stream.ts`):
  - `StreamPhase` / `probeDisconnect` 仅将 `completed` 判为完成、将 `failed` 判为失败，对未来非终态挂起状态（如 `awaiting_input`）不误覆盖为 `failed`。
- Produces (`frontend/src/stores/stream-reducer.ts`):
  - 利用 Redis Stream ID (`ms-seq`) 单调递增特性或 `Set` 索引替代 `seenEventIds.includes(...)` 线性扫描，消除长流二次方复杂度。

- [ ] **Step 1: 在 `contracts.test.ts` 与 `reducer.test.ts` 中编写测试**
  - 测试默认运行时解析含未知附加字段的 `TurnResponse` / `IncomingSseEvent` 不抛 `ValidationError`；开启 `setStrictKeyValidation(true)` 后对未知字段抛 `ValidationError`；
  - 测试 `reduceStreamEvent` 高频重复/乱序/递增 Redis Stream ID 去重正确性。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/streaming/` 确认新用例 FAIL**
- [ ] **Step 3: 实现 `validation.ts`、`conversation-stream.ts` 与 `stream-reducer.ts` 改动**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/streaming/` 与 `pnpm --dir frontend typecheck` 确认全部 PASS**

## Handover / Verification

完成 P05 全部 Task 后运行：
```bash
pnpm --dir frontend typecheck
pnpm --dir frontend test
```
确认全量零错误、零新增告警后再进入 P06。
