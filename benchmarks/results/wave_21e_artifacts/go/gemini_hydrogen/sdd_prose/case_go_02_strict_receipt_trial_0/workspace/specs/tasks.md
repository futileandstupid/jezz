# Tasks: Settlement Receipt Package (`settle`)

## Phase 1: Package Setup & Domain Model

- [x] 1.1 Initialize the `settle` package in `settle/receipt.go` targeting Go 1.24+ with standard library imports (`bytes`, `encoding/json`, `fmt`, `io`) and package constants `maxIdentifierBytes = 128` and `maxFeeBasisPoints = 10_000`.
- [x] 1.2 Define the `SettlementReceipt` struct in `settle/receipt.go` with exact field names and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## Phase 2: Validation, Exact Arithmetic & Strict JSON Decoding

- [x] 2.1 Implement `(r SettlementReceipt) Validate() error` in `settle/receipt.go` to enforce `1 <= len(r.TxID) <= 128` (REQ-1), `1 <= len(r.AccountID) <= 128` (REQ-1), `r.AmountCents > 0` (REQ-2), and `0 <= r.FeeBps <= 10_000` (REQ-3), returning descriptive errors on violation and `nil` when valid (REQ-4).
- [x] 2.2 Implement `(r SettlementReceipt) NetCents() int64` in `settle/receipt.go` using exact 64-bit integer arithmetic `r.AmountCents - (r.AmountCents * r.FeeBps) / maxFeeBasisPoints` with no floating-point conversions (REQ-5).
- [x] 2.3 Implement `DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `dec.DisallowUnknownFields()` (REQ-6), rejecting any trailing JSON tokens or non-EOF data via `dec.Token()` (REQ-7), and calling `r.Validate()` before returning `(r, nil)` (REQ-8) without discarding any errors.

## Phase 3: Unit Tests & Verification

- [x] 3.1 Create `settle/receipt_test.go` with table-driven unit tests for `SettlementReceipt.Validate()` covering valid receipts, boundary values (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`), and invalid inputs (`TxID`/`AccountID` empty or 129 bytes, `AmountCents <= 0`, `FeeBps < 0`, `FeeBps > 10_000`).
- [x] 3.2 Add table-driven unit tests in `settle/receipt_test.go` for `SettlementReceipt.NetCents()` verifying exact division (`10_000` with `250` bps -> `9750`), integer truncation (`105` with `100` bps -> `104`), zero fee (`FeeBps == 0`), and 100% fee (`FeeBps == 10_000`).
- [x] 3.3 Add unit tests in `settle/receipt_test.go` for `DecodeSettlement(raw []byte)` covering valid JSON payloads, trailing whitespace, unknown fields (`"extra":true`), concatenated JSON objects / trailing non-whitespace tokens, malformed JSON, and syntactically valid JSON failing post-decode `Validate()`.
- [x] 3.4 Run `go test ./...` (and `go vet ./...`) to verify all `settle` package tests pass with zero warnings or errors.