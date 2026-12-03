# Tasks: `settle` Settlement Receipt Package

## 1. Package Setup & Data Model (`settle/receipt.go`)

- [ ] 1.1 Create `settle/receipt.go` in package `settle` targeting Go 1.24+ with standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`).
- [ ] 1.2 Define internal package constants for domain bounds (`maxIdentifierLength = 128`, `minFeeBps = int64(0)`, `maxFeeBps = int64(10_000)`, `bpsDenominator = int64(10_000)`).
- [ ] 1.3 Define `type SettlementReceipt struct` with exact fields and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## 2. Domain Validation & Exact Integer Arithmetic (`settle/receipt.go`)

- [ ] 2.1 Implement `func (r SettlementReceipt) Validate() error` enforcing `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, returning a descriptive non-nil `error` on violation and `nil` when valid.
- [ ] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator` using pure `int64` integer arithmetic with zero `float32` or `float64` operations.

## 3. Strict JSON Decoding (`settle/receipt.go`)

- [ ] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` initializing `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()` enabled before decoding into `SettlementReceipt`.
- [ ] 3.2 Add trailing token and non-whitespace garbage detection via a subsequent `dec.Decode(&trailing)` check requiring `errors.Is(err, io.EOF)`, returning a zero `SettlementReceipt{}` and a descriptive error if extra JSON values or trailing bytes are present.
- [ ] 3.3 Invoke `receipt.Validate()` after successful JSON decoding, wrapping underlying errors with `%w`, always returning a zero `SettlementReceipt{}` on error, and ensuring no errors are discarded via `_`.

## 4. Unit Testing & Verification (`settle/receipt_test.go`)

- [ ] 4.1 Create `settle/receipt_test.go` with table-driven `TestSettlementReceiptValidate` covering valid nominal receipts, 1-byte and 128-byte identifier boundaries, empty and 129-byte `TxID`/`AccountID` rejections, non-positive `AmountCents` (`0`, `-1`, `-100`), and `FeeBps` boundaries (`-1`, `0`, `10_000`, `10_001`).
- [ ] 4.2 Add table-driven `TestSettlementReceiptNetCents` covering nominal calculation (`10000`, `250` -> `9750`), exact integer division truncation (`999`, `333` -> `966`), zero fee (`5000`, `0` -> `5000`), full fee (`5000`, `10_000` -> `0`), and sub-cent fee truncation (`1`, `9_999` -> `1`).
- [ ] 4.3 Add table-driven `TestDecodeSettlement` covering valid JSON payloads (including leading/trailing whitespace), unknown JSON fields, trailing JSON objects/tokens/garbage, empty/`nil`/whitespace-only/malformed/`null` inputs, field type mismatches, and syntactically valid JSON failing `Validate()`, asserting a zero `SettlementReceipt{}` on every error.
- [ ] 4.4 Run `go test -v ./settle/...` and `go vet ./settle/...` to verify all tests pass and static analysis succeeds without issues.
