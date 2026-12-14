# Phase 2.2 P04：设计真值同步、测试扩充与全量验收交接 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 `DESIGN.md` 与 `PRODUCT.md` 品牌主色统一收口为「麦芽翠绿（Sprout Emerald）」，补充完整的 Vitest 与 Playwright E2E 回归覆盖，运行全量前后端质量门禁并回写交接文档。

**Architecture:** 文档与代码单一真值对齐；Playwright E2E 覆盖 Overview Popover、Pin 停靠、Dock 切换、`1280×800` 自动软收起左栏、表格/HTML 手机视图、全屏弹窗不溢出且保状态、视频关栏停播及整区拖拽上传。

**Tech Stack:** Markdown, Vitest, Playwright, Vite, pnpm

**Spec:** `docs/specs/phase2.2/SPEC.md`

## Global Constraints

- 不得降低任何 Ruff / mypy / TypeScript / ESLint 严格选项；
- E2E 仅使用路由拦截可控 Fake，不依赖真实外部 LLM/OSS；
- 所有门禁命令必须真实执行并记录实测输出。

---

### Task 1: 同步 `DESIGN.md` 与 `PRODUCT.md` 为麦芽翠绿单一真值（`F17`）

**Files:**
- Modify: `DESIGN.md`
- Modify: `PRODUCT.md`

- [ ] **Step 1: Update brand colors in `DESIGN.md` frontmatter and body from Merchant Coral (`#ce411f`) to Sprout Emerald (`#16794a` / `#198754` / `#4ade80`) matching `frontend/src/styles/tokens.css`, and document Overview Popover + Generic Right Slot + E-commerce Previewers**
- [ ] **Step 2: Update `PRODUCT.md` Brand Commitments and Operating Context to match Sprout Emerald & Phase 2.1/2.2 actual workflows**

### Task 2: 扩充 Vitest 单元测试与 Playwright E2E（`frontend/e2e/files.spec.ts`）

**Files:**
- Modify: `frontend/e2e/files.spec.ts`
- Modify: `frontend/tests/unit/*.test.ts` (verify all assertions reflect Phase 2.2 contract)

- [ ] **Step 1: Update `frontend/e2e/files.spec.ts` to verify direct upload, SSE artifact card, Overview Popover -> Pin -> Dock switcher -> Unpin, `1280x800` auto-soft-collapse, HTML sandbox + 375px mobile toggle, CSV numeric right-align + search, fullscreen `xl` modal geometry + state preservation + `Escape` stack, and file deletion via More menu**
- [ ] **Step 2: Run full frontend checks: `pnpm --dir frontend typecheck`, `pnpm --dir frontend test`, `pnpm --dir frontend build`, and Playwright E2E**

### Task 3: 更新 SPEC、Plan 总览与 `docs/plans/overview.md` 交接状态

**Files:**
- Modify: `docs/specs/phase2.2/SPEC.md`
- Modify: `docs/plans/phase2.2/00-overview.md`
- Modify: `docs/plans/overview.md`

- [ ] **Step 1: Mark SPEC & Plans Completed with actual command outputs and handoff summary**
