# Implementation Tasks: Go Package `settle` (`SettlementReceipt`)

## 1. Package & Data Model (`settle/receipt.go`)

- [ ] 1.1 Create `settle/receipt.go` in package `settle` with unexported constants (`maxIDBytes = 128`, `maxFeeBps = 10_000`, `bpsDenominator = 10_000`) and `type SettlementReceipt struct` with exact fields and JSON struct tags (`tx_id`, `account_id`, `amount_cents`, `fee_bps`) (REQ-1).

## 2. Validation & Exact Integer Arithmetic (`settle/receipt.go`)

- [ ] 2.1 Implement `func (r SettlementReceipt) Validate() error` enforcing byte-length bounds `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, returning descriptive errors on violation and `nil` when valid (REQ-2, REQ-3, REQ-4, REQ-5, REQ-6).
- [ ] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` strictly with `int64` integer arithmetic and without floating-point operations (REQ-7).

## 3. Strict JSON Decoding (`settle/receipt.go`)

- [ ] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` using `json.NewDecoder(bytes.NewReader(raw))` with `dec.DisallowUnknownFields()`, returning a zero `SettlementReceipt{}` and wrapped error on empty input, malformed/truncated JSON, type mismatches, or unknown fields (REQ-8, REQ-9, REQ-11).
- [ ] 3.2 Add trailing-token detection in `DecodeSettlement` via a second `dec.Decode(&trailing)` expecting `io.EOF`, allowing trailing whitespace while rejecting any trailing JSON value or non-JSON garbage bytes with a zero `SettlementReceipt{}` and descriptive error (REQ-10).
- [ ] 3.3 Invoke `receipt.Validate()` after successful single-document decoding in `DecodeSettlement`, returning a zero `SettlementReceipt{}` and the validation error if validation fails (REQ-12).

## 4. Automated Unit Test Suite & Verification (`settle/receipt_test.go`)

- [ ] 4.1 Create `settle/receipt_test.go` with table-driven `TestSettlementReceiptValidate` covering nominal receipts, valid boundary values (`len(TxID) == 1/128`, `len(AccountID) == 1/128`, `AmountCents == 1`, `FeeBps == 0/10_000`), and invalid inputs (empty/129-byte IDs, `AmountCents == 0/-100`, `FeeBps == -1/10_001`) (REQ-2 through REQ-6, REQ-13).
- [ ] 4.2 Add table-driven `TestSettlementReceiptNetCents` covering standard fee (`10000` @ `250` bps -> `9750`), zero fee (`5000` @ `0` bps -> `5000`), full fee (`1` @ `10_000` bps -> `0`), exact integer truncation (`100` @ `333` bps -> `97`), and total-cent conservation (REQ-7, REQ-13).
- [ ] 4.3 Add table-driven `TestDecodeSettlement` covering valid JSON, trailing whitespace (`"   \n\t "`), unknown JSON fields, trailing second JSON objects and literals, trailing non-JSON garbage, empty/whitespace-only/malformed JSON, and valid JSON failing `Validate()`, asserting a zero `SettlementReceipt{}` and non-nil error on every failure case (REQ-8 through REQ-13).
- [ ] 4.4 Run `go test -v ./...` and `go vet ./...` to confirm all tests pass cleanly on Go 1.24+ with no discarded errors and no floating-point usage.
