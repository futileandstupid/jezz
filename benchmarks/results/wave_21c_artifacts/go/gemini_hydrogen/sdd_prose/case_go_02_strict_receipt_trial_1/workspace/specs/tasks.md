# Tasks: Settlement Receipt (`settle`)

## Phase 1: Package & Data Model Setup

- [x] 1.1 Create `settle/receipt.go` with `package settle`, standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), and internal constants `maxIDLength = 128` and `maxFeeBps = 10_000`.
- [x] 1.2 Define the `SettlementReceipt` struct in `settle/receipt.go` with exact fields and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## Phase 2: Domain Validation, Exact Arithmetic & Strict JSON Decoding

- [x] 2.1 Implement `func (r SettlementReceipt) Validate() error` in `settle/receipt.go` to enforce `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, returning a descriptive non-nil `error` on violation and `nil` when valid (REQ-1).
- [x] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` in `settle/receipt.go` using exact `int64` integer arithmetic (`r.AmountCents - (r.AmountCents * r.FeeBps) / maxFeeBps`) with no floating-point operations (REQ-2).
- [x] 2.3 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, rejecting empty/whitespace-only inputs, malformed JSON, unknown fields, and any trailing JSON tokens or non-whitespace trailing data without discarding errors via `_` (REQ-3, REQ-4, REQ-5).

## Phase 3: Unit Testing (`settle/receipt_test.go`)

- [x] 3.1 Create `settle/receipt_test.go` in `package settle` with table-driven `TestSettlementReceipt_Validate` covering valid receipts, boundary ID lengths (`1` and `128`), empty and oversized (`129`) `TxID`/`AccountID`, non-positive `AmountCents` (`0`, `-1`), and `FeeBps` bounds (`0`, `10_000`, `-1`, `10_001`) (REQ-1, REQ-6).
- [x] 3.2 Add table-driven `TestSettlementReceipt_NetCents` in `settle/receipt_test.go` verifying exact integer truncation (`AmountCents: 1005, FeeBps: 250 -> 980`) and boundary fee rates (`0` bps -> `5000`, `10_000` bps -> `0`) (REQ-2, REQ-6).
- [x] 3.3 Add table-driven `TestDecodeSettlement` in `settle/receipt_test.go` covering valid JSON (with and without surrounding whitespace), unknown JSON fields, empty/whitespace-only inputs (`nil`, `[]byte{}`, `[]byte("   ")`), malformed JSON, trailing JSON objects, and trailing non-JSON text (REQ-3, REQ-4, REQ-5, REQ-6).

## Phase 4: Verification

- [x] 4.1 Run `go test -v ./settle/...` and `go vet ./settle/...` targeting Go 1.24+ and confirm all tests and checks pass without discarded errors or warnings (REQ-6).
