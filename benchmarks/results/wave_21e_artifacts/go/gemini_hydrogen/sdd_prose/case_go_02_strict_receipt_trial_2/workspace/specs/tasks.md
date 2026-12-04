# Tasks: Settlement Receipt (`settle`)

## Phase 1: Package & Data Model (`settle/receipt.go`)

- [ ] 1.1 Create `settle/receipt.go` with `package settle`, standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), and package-level constants `maxIDLength = 128` and `bpsDenominator = int64(10_000)`.
- [ ] 1.2 Define the `SettlementReceipt` struct with exact field names, types, and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## Phase 2: Strict JSON Decoding (`DecodeSettlement`)

- [ ] 2.1 Implement `DecodeSettlement(raw []byte) (SettlementReceipt, error)` using `json.NewDecoder(bytes.NewReader(raw))` configured with `dec.DisallowUnknownFields()`, returning an explicit wrapped error if decoding fails due to empty input, malformed JSON, type mismatches, or unknown fields (REQ-1, REQ-3, REQ-9).
- [ ] 2.2 Add trailing-token rejection after the primary decode by calling `dec.Decode(&trailing)` and returning a non-nil `error` when `err == nil` (extra JSON value) or `!errors.Is(err, io.EOF)` (malformed trailing data), ensuring no errors are discarded via `_` (REQ-2, REQ-9).

## Phase 3: Domain Validation & Exact Arithmetic (`Validate`, `NetCents`)

- [ ] 3.1 Implement `(r SettlementReceipt) Validate() error` with sequential early-return guard clauses enforcing `TxID` length in `1..128`, `AccountID` length in `1..128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, returning explicit descriptive errors on failure and `nil` when valid (REQ-4, REQ-5, REQ-6, REQ-7, REQ-9).
- [ ] 3.2 Implement `(r SettlementReceipt) NetCents() int64` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator` using pure `int64` integer arithmetic with no floating-point conversions (REQ-8).

## Phase 4: Unit Testing & Verification (`settle/receipt_test.go`)

- [ ] 4.1 Create `settle/receipt_test.go` with table-driven `TestDecodeSettlement` covering valid payloads, trailing whitespace, unknown JSON fields (`"extra":true`), trailing JSON objects, trailing invalid tokens, empty/nil slices, truncated JSON, and field type mismatches.
- [ ] 4.2 Add table-driven `TestSettlementReceiptValidate` covering valid receipts, boundary values (`len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`), empty and 129-byte identifiers, `AmountCents <= 0`, and `FeeBps < 0` or `FeeBps > 10_000`.
- [ ] 4.3 Add table-driven `TestSettlementReceiptNetCents` verifying standard calculation (`10000`, `250` -> `9750`), integer division truncation (`1001`, `250` -> `976`), and fee boundaries (`AmountCents = 1`, `FeeBps = 0` -> `1`; `FeeBps = 10_000` -> `0`).
- [ ] 4.4 Run `go test -v ./settle/...` and `go vet ./settle/...` to confirm all tests pass cleanly and no errors are ignored.
