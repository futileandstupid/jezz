# Tasks: Settlement Receipt Package (`settle`)

## 1. Package Setup & Data Model (`settle/receipt.go`)

- [x] 1.1 Create `settle/receipt.go` targeting Go 1.24+ with `package settle` and standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`).
- [x] 1.2 Define internal package constants `maxIDLen = 128` and `bpsDenominator = int64(10_000)`.
- [x] 1.3 Define the exported `SettlementReceipt` struct with fields `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## 2. Core Domain Logic (`settle/receipt.go`)

- [x] 2.1 Implement `func (r SettlementReceipt) Validate() error` enforcing `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, returning descriptive errors on violation and `nil` when valid (R1.1–R1.5).
- [x] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator` using exact `int64` arithmetic with zero floating-point operations (R2.1).
- [x] 2.3 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, rejecting empty/malformed JSON and unknown fields, verifying a second `Decode` returns `io.EOF` to reject trailing tokens, calling `r.Validate()`, and returning zero `SettlementReceipt{}` on any error without discarding errors (R3.1–R3.4).

## 3. Unit Tests & Verification (`settle/receipt_test.go`)

- [x] 3.1 Create `settle/receipt_test.go` in `package settle` with table-driven tests for `Validate()` covering valid boundary values (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`) and invalid inputs (empty/129-byte `TxID` and `AccountID`, `AmountCents <= 0`, `FeeBps < 0`, `FeeBps > 10_000`).
- [x] 3.2 Add table-driven unit tests for `NetCents()` verifying standard fee calculation (`10000` at `250` bps -> `9750`), deterministic integer truncation (`105` at `150` bps -> `104`), and `0` / `10_000` bps boundaries (`1` at `0` bps -> `1`; `1` at `10_000` bps -> `0`).
- [x] 3.3 Add table-driven unit tests for `DecodeSettlement()` verifying valid JSON with optional surrounding whitespace, rejection of unknown JSON fields, rejection of empty/whitespace-only and malformed JSON, rejection of trailing JSON tokens (e.g., `{}` or trailing scalar values), and propagation of `Validate()` errors with zero `SettlementReceipt{}` returned.
- [x] 3.4 Run `go test -v ./settle/...` and verify all unit tests pass without skipped or relaxed assertions.
