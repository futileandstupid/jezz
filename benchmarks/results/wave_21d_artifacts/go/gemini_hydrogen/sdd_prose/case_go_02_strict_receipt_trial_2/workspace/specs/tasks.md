# Tasks: Settlement Receipt Package (`settle`)

## Phase 1: Package Structure & Public Types

- [x] 1.1 Create `settle/receipt.go` with `package settle`, standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), and unexported package constants (`maxIDBytes = 128`, `maxFeeBps = 10_000`, `bpsDenominator = 10_000`).
- [x] 1.2 Define the `SettlementReceipt` struct in `settle/receipt.go` with exact fields and JSON tags (`TxID string`, `AccountID string`, `AmountCents int64`, `FeeBps int64` mapped to `tx_id`, `account_id`, `amount_cents`, `fee_bps`).

## Phase 2: Domain Validation & Exact Integer Arithmetic

- [x] 2.1 Implement `(r SettlementReceipt) Validate() error` in `settle/receipt.go` to reject empty or `> 128` byte `TxID` (`REQ-1.1`), empty or `> 128` byte `AccountID` (`REQ-1.2`), `AmountCents <= 0` (`REQ-2.1`), and `FeeBps < 0 || FeeBps > 10_000` (`REQ-2.2`), returning `nil` when all invariants hold (`REQ-2.3`).
- [x] 2.2 Implement `(r SettlementReceipt) NetCents() int64` in `settle/receipt.go` using exact `int64` integer arithmetic `r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator` with no floating-point operations (`REQ-3.1`).

## Phase 3: Strict JSON Decoding

- [x] 3.1 Implement `DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `dec.DisallowUnknownFields()` (`REQ-4.1`, `REQ-4.2`).
- [x] 3.2 Add trailing-token rejection in `DecodeSettlement` by attempting a second `dec.Decode(&trailing)` and returning an error unless `errors.Is(err, io.EOF)` (`REQ-4.3`).
- [x] 3.3 Call `receipt.Validate()` before returning in `DecodeSettlement`, ensuring empty/malformed inputs, `null`, unknown fields, trailing tokens, and invalid field values all return `SettlementReceipt{}` and a descriptive non-nil `error` (`REQ-4.4`, `REQ-4.5`).

## Phase 4: Unit Tests & Verification

- [x] 4.1 Create `settle/receipt_test.go` with `TestDecodeSettlement_Valid` covering standard valid JSON decoding (`NetCents() == 9750`) and valid payloads with trailing whitespace (`"  \n"`).
- [x] 4.2 Add `TestDecodeSettlement_Errors` in `settle/receipt_test.go` covering unknown fields, trailing JSON objects/scalars, trailing non-JSON data, empty/whitespace-only inputs, `null`, malformed JSON, and valid JSON failing `Validate()`.
- [x] 4.3 Add `TestSettlementReceipt_Validate` in `settle/receipt_test.go` covering boundary lengths for `TxID` and `AccountID` (`0`, `1`, `128`, `129`), `AmountCents` (`-1`, `0`, `1`), and `FeeBps` (`-1`, `0`, `10_000`, `10_001`).
- [x] 4.4 Add `TestSettlementReceipt_NetCents` in `settle/receipt_test.go` covering standard fee calculation (`10000` @ `250` bps -> `9750`), integer division truncation (`101` @ `333` bps -> `98`), zero fee (`0` bps), and full fee (`10_000` bps).
- [x] 4.5 Run `go test ./settle/...` and verify all tests in `settle/receipt_test.go` pass without warnings or errors (`REQ-5.1`).