# Implementation Tasks: `settle` Package

## 1. Package Setup & Data Model (`settle/receipt.go`)

- [ ] 1.1 Create `settle/receipt.go` declaring `package settle` targeting Go 1.24+ with standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`) and unexported domain constants (`maxIDLength = 128`, `minFeeBps = int64(0)`, `maxFeeBps = int64(10_000)`, `bpsDenominator = int64(10_000)`).
- [ ] 1.2 Define the exported `SettlementReceipt` struct with exact fields and JSON struct tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## 2. Domain Validation & Exact Integer Net Calculation (`settle/receipt.go`)

- [ ] 2.1 Implement `func (r SettlementReceipt) Validate() error` validating `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, returning a descriptive non-nil `error` on the first violation and `nil` when all invariants hold.
- [ ] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator` using exclusively `int64` integer arithmetic with no floating-point operations.

## 3. Strict JSON Decoding (`settle/receipt.go`)

- [ ] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` initializing `json.NewDecoder(bytes.NewReader(raw))` with `dec.DisallowUnknownFields()`, decoding into `SettlementReceipt`, and returning `SettlementReceipt{}` with a wrapped error on decode failure.
- [ ] 3.2 Add trailing token and garbage rejection in `DecodeSettlement` via a second `dec.Decode(&trailing)` call: return `SettlementReceipt{}` and a descriptive error if `err == nil` (unexpected trailing JSON token) or if `!errors.Is(err, io.EOF)` (trailing non-JSON data).
- [ ] 3.3 Call `receipt.Validate()` after strict decoding in `DecodeSettlement`, returning `SettlementReceipt{}` and the validation error on failure or `receipt, nil` on success, ensuring no errors are discarded via `_`.

## 4. Unit Testing & Verification (`settle/receipt_test.go`)

- [ ] 4.1 Create `settle/receipt_test.go` with table-driven `TestDecodeSettlement_Valid` covering standard payloads (`tx-1001`, `acct-42`, `10000`, `250` -> `NetCents() == 9750`), surrounding whitespace/newlines, and valid boundary values (`len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10000`).
- [ ] 4.2 Add table-driven `TestDecodeSettlement_Errors` verifying that unknown JSON fields, trailing JSON objects/primitives, trailing non-JSON garbage, empty and whitespace-only inputs, malformed JSON, wrong JSON field types, and domain validation failures all return zero-value `SettlementReceipt{}` and a non-nil `error`.
- [ ] 4.3 Add table-driven `TestSettlementReceipt_Validate` covering empty and 129-byte `TxID` and `AccountID`, non-positive `AmountCents` (`0`, `-500`), out-of-range `FeeBps` (`-1`, `10001`), and valid boundary combinations (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10000`).
- [ ] 4.4 Add table-driven `TestSettlementReceipt_NetCents` verifying exact integer arithmetic and cent conservation for standard fees (`10000`, `250` -> `9750`), truncating integer division (`1001`, `333` -> `968`), zero fee (`FeeBps == 0` -> `AmountCents`), full fee (`FeeBps == 10000` -> `0`), and sub-cent truncation (`1`, `9999` -> `1`).
- [ ] 4.5 Execute `go test -v ./...` and `go vet ./...` to confirm all tests pass cleanly and update all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.
