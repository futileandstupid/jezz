# Tasks: `settle` Settlement Receipt Package

## Phase 1: Package Structure & Data Model

- [ ] 1.1 Create `settle/receipt.go` in `package settle` with Go standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`) and unexported constants `maxIDLength = 128` and `maxFeeBps = 10_000`.
- [ ] 1.2 Define `SettlementReceipt` in `settle/receipt.go` with exact exported fields and JSON tags (`TxID string` `json:"tx_id"`, `AccountID string` `json:"account_id"`, `AmountCents int64` `json:"amount_cents"`, `FeeBps int64` `json:"fee_bps"`).

## Phase 2: Domain Validation & Exact Integer Arithmetic

- [ ] 2.1 Implement `func (r SettlementReceipt) Validate() error` in `settle/receipt.go` to check `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, returning descriptive errors on violation and `nil` when valid.
- [ ] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` in `settle/receipt.go` using exact `int64` arithmetic `r.AmountCents - (r.AmountCents * r.FeeBps) / maxFeeBps` with no floating-point types.

## Phase 3: Strict JSON Decoding

- [ ] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` configured with `DisallowUnknownFields()`, returning `SettlementReceipt{}` and a wrapped error on decode failure.
- [ ] 3.2 Add trailing token and trailing data rejection in `DecodeSettlement` via a second `dec.Decode(&trailing)` call that rejects `err == nil` and any error where `!errors.Is(err, io.EOF)`, while allowing harmless trailing whitespace.
- [ ] 3.3 Call `receipt.Validate()` in `DecodeSettlement` after successful decoding and return `SettlementReceipt{}, err` if validation fails, verifying no error is discarded via `_`.

## Phase 4: Unit Tests & Verification

- [ ] 4.1 Create `settle/receipt_test.go` with table-driven `TestDecodeSettlement_Valid` covering standard settlement JSON, harmless trailing whitespace, and valid boundary inputs.
- [ ] 4.2 Add table-driven `TestDecodeSettlement_Errors` in `settle/receipt_test.go` covering unknown fields, trailing JSON objects, trailing non-JSON garbage, empty/whitespace-only/malformed/`null` JSON, wrong field types, and validation failures, asserting a zero `SettlementReceipt` is returned on every error.
- [ ] 4.3 Add table-driven `TestSettlementReceipt_Validate` in `settle/receipt_test.go` covering boundary values for `TxID` length (`0`, `1`, `128`, `129`), `AccountID` length (`0`, `1`, `128`, `129`), `AmountCents` (`-100`, `0`, `1`), and `FeeBps` (`-1`, `0`, `250`, `10000`, `10001`).
- [ ] 4.4 Add table-driven `TestSettlementReceipt_NetCents` in `settle/receipt_test.go` covering standard fee deduction (`10000` at `250` bps -> `9750`), integer truncation (`1001` at `333` bps -> `968`), boundary fees (`0` bps and `10000` bps), and large `int64` amounts without floating-point precision loss.
- [ ] 4.5 Run `go test -v ./...` and `go vet ./...` to verify all unit tests pass cleanly with zero errors or warnings.
