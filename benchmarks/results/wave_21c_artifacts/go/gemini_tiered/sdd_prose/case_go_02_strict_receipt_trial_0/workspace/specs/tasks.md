# Implementation & Verification Tasks: `settle` Package (`tasks.md`)

## 1. Package & Data Model Setup (`settle/receipt.go`)

- [x] 1.1 Create `settle/receipt.go` with `package settle`, standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), and package-private constants (`maxIDBytes = 128`, `minFeeBps = 0`, `maxFeeBps = 10_000`, `bpsDenominator = 10_000`).
- [x] 1.2 Define the exported `SettlementReceipt` struct in `settle/receipt.go` with exact fields and JSON struct tags (`TxID string` `json:"tx_id"`, `AccountID string` `json:"account_id"`, `AmountCents int64` `json:"amount_cents"`, `FeeBps int64` `json:"fee_bps"`).

## 2. Domain Validation & Exact Integer Arithmetic (`settle/receipt.go`)

- [x] 2.1 Implement `func (r SettlementReceipt) Validate() error` enforcing `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, returning a descriptive non-nil `error` on violation and `nil` on success (`REQ-VAL-01` through `REQ-VAL-05`).
- [x] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator` strictly in `int64` arithmetic with zero floating-point operations (`REQ-NET-01` through `REQ-NET-03`).

## 3. Strict JSON Decoding (`settle/receipt.go`)

- [x] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` using `json.NewDecoder(bytes.NewReader(raw))` configured with `DisallowUnknownFields()` (`REQ-DEC-01`, `REQ-DEC-02`, `REQ-DEC-04`).
- [x] 3.2 Add trailing-token verification via a second `dec.Decode(&trailing)` call asserting `errors.Is(err, io.EOF)` so benign whitespace is accepted while extra JSON values or trailing garbage bytes are rejected (`REQ-DEC-03`, `REQ-DEC-06`).
- [x] 3.3 Invoke `receipt.Validate()` after decoding and ensure every error path returns a zero `SettlementReceipt{}` and a descriptive/wrapped non-nil `error` without discarding errors via `_` (`REQ-DEC-05`, `REQ-QUAL-01`).

## 4. Unit Tests (`settle/receipt_test.go`)

- [x] 4.1 Create `settle/receipt_test.go` and implement table-driven `TestSettlementReceiptValidate` covering valid receipts (standard, 1-byte and 128-byte IDs, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`) and invalid cases (empty/129-byte `TxID` and `AccountID`, `AmountCents == 0` and `-100`, `FeeBps == -1` and `10_001`).
- [x] 4.2 Implement table-driven `TestSettlementReceiptNetCents` verifying standard fee calculation (`10000`, `250` -> `9750`), non-divisible integer truncation (`1001`, `333` -> `968`), zero fee (`5000`, `0` -> `5000`), full fee (`5000`, `10_000` -> `0`), and small sub-cent fee (`1`, `50` -> `1`).
- [x] 4.3 Implement table-driven `TestDecodeSettlement` covering valid payloads (with and without leading/trailing whitespace) plus `NetCents()` checks, unknown JSON fields, trailing second JSON objects, trailing non-JSON garbage, empty/whitespace/malformed/`null` inputs, and domain validation failures, asserting zero `SettlementReceipt{}` on every error path (`REQ-QUAL-02`).

## 5. Verification & Completion

- [x] 5.1 Run `go test -v ./...` and `go vet ./...` to confirm all unit tests pass on Go 1.24+ with zero errors or static analysis warnings.
- [x] 5.2 Confirm all exported symbols, JSON tags, and file paths match `spec.md` and `design.md`, and mark all completed checklist items in `tasks.md` as `- [x]`.