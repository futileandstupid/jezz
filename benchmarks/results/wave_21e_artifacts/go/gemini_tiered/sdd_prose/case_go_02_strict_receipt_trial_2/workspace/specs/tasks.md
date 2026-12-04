# Tasks: Settlement Receipt (`settle`)

## 1. Package & Model Setup

- [x] 1.1 Create `settle/receipt.go` in package `settle` (targeting Go 1.24+) with the exact `SettlementReceipt` struct (`TxID`, `AccountID`, `AmountCents`, `FeeBps` with JSON tags `tx_id`, `account_id`, `amount_cents`, `fee_bps`) and package-private constants (`maxIdentifierLength = 128`, `maxFeeBps = int64(10_000)`).

## 2. Core Domain Logic (`Validate` & `NetCents`)

- [x] 2.1 Implement `func (r SettlementReceipt) Validate() error` in `settle/receipt.go` checking `TxID` length (`1..128`), `AccountID` length (`1..128`), `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, returning descriptive errors on violation and `nil` when valid (`REQ-VAL-01`–`REQ-VAL-05`).
- [x] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` in `settle/receipt.go` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / maxFeeBps` using exact `int64` integer arithmetic with no floating-point operations (`REQ-NET-01`–`REQ-NET-03`).

## 3. Hardened JSON Decoding (`DecodeSettlement`)

- [x] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, returning `SettlementReceipt{}` and a wrapped error on empty input, malformed syntax, type mismatch, or unknown fields (`REQ-DEC-01`–`REQ-DEC-03`).
- [x] 3.2 Add trailing-token rejection in `DecodeSettlement` by calling `dec.Decode(&trailing)` and returning `SettlementReceipt{}` and a descriptive error whenever `!errors.Is(err, io.EOF)`, while permitting surrounding/trailing JSON whitespace (`REQ-DEC-04`).
- [x] 3.3 Invoke `receipt.Validate()` after successful single-object decoding in `DecodeSettlement`, returning `SettlementReceipt{}` and the validation error on failure or `receipt, nil` on success, ensuring no errors are discarded via `_` (`REQ-DEC-05`, `REQ-DEC-06`, `REQ-ENG-01`).

## 4. Unit Tests & Verification (`settle/receipt_test.go`)

- [x] 4.1 Create `settle/receipt_test.go` with table-driven `TestSettlementReceiptValidate` covering valid standard receipts, exact boundary values (`len` 1 and 128 for `TxID`/`AccountID`, `AmountCents == 1`, `FeeBps == 0` and `10_000`), and invalid inputs (empty and 129-byte IDs, `AmountCents` `0` and `-500`, `FeeBps` `-1` and `10_001`).
- [x] 4.2 Add table-driven `TestSettlementReceiptNetCents` in `settle/receipt_test.go` verifying exact `int64` calculations for standard fees (`10000`, `250` -> `9750`), truncation toward zero (`101`, `333` -> `98`), zero fee (`FeeBps: 0`), full fee (`FeeBps: 10_000` -> `0`), and small-amount truncation (`1`, `9999` -> `1`).
- [x] 4.3 Add table-driven `TestDecodeSettlement` in `settle/receipt_test.go` covering valid JSON with surrounding/trailing whitespace, unknown fields, trailing second JSON object, trailing scalar/garbage bytes, malformed JSON, empty input, JSON `null`, and valid JSON failing `Validate()`, asserting zero-value `SettlementReceipt{}` on every error (`REQ-ENG-02`).
- [x] 4.4 Run `go vet ./...` and `go test -v ./...` to verify all unit tests pass and all specification constraints are satisfied.
