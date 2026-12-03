# Project Engineering Constitution (SDD Governance)

## Article I — Specification Primacy
Specifications (`spec.md`, `design.md`, `tasks.md`) are the authoritative source of truth.
Preserve all exact package paths, class/enum names, field names, and function signatures.

## Article II — Type Safety & Data Modeling
Target Node-native TypeScript (`erasableSyntaxOnly`). Annotate all parameters, return types, and `readonly` interfaces explicitly without `any`, and author `node:test` suites under `tests/`.

## Article III — Exact Financial & Integer Arithmetic
Never use floating-point arithmetic (`float`) for monetary cent calculations or pro-rata splits;
use exact integer arithmetic so total cents are strictly conserved.

## Article IV — Security & Input Containment
Always use parameterized SQL placeholders (`?`), confine filesystem paths inside trusted root
directories (blocking `../` and symlink escapes), and reject malformed or unexpected JSON fields.

## Article V — Fault Handling & Bounded Execution
Raise descriptive exceptions (`ValueError`) on invalid inputs without silently swallowing errors
(`except Exception: pass`), and guard graph/loop traversals against cycles and unbounded steps.

## Article VI — Cohesion & Clean Control Flow
Keep classes focused on a single cohesive responsibility without unrelated stateless methods,
and prefer lookup tables over long `if/elif` chains.

## Article VII — Verification & Task Completion
Author `pytest` unit tests covering normal flows and edge cases, and toggle every checklist item
in `tasks.md` from `- [ ]` to `- [x]` once implemented.
