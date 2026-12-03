# Tasks: Go `settle` Package (`SettlementReceipt`)

## Phase 1: Core Package & Data Model (`settle/receipt.go`)

- [x] 1.1 Create `settle/receipt.go` in package `settle` targeting Go 1.24+ with standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`) and internal validation/arithmetic constants (`maxIdentifierBytes = 128`, `minFeeBps = 0`, `maxFeeBps = 10_000`, `bpsDenominator = 10_000`).
- [x] 1.2 Define the exported `SettlementReceipt` struct with exact fields and JSON struct tags (`TxID` `json:"tx_id"`, `AccountID` `json:"account_id"`, `AmountCents` `json:"amount_cents"`, `FeeBps` `json:"fee_bps"`).

## Phase 2: Validation, Exact Integer Arithmetic & Strict JSON Decoding (`settle/receipt.go`)

- [x] 2.1 Implement `func (r SettlementReceipt) Validate() error` enforcing non-empty and `<= 128` byte limits on `TxID` and `AccountID`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, returning descriptive errors on violation and `nil` on valid receipts (REQ-1 through REQ-5).
- [x] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` computing `r.AmountCents - (r.AmountCents*r.FeeBps)/bpsDenominator` using exclusively `int64` integer arithmetic with zero floating-point operations (REQ-6).
- [x] 2.3 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, decoding into `SettlementReceipt`, checking a follow-up `dec.Decode(&trailing)` for `io.EOF` to reject trailing tokens/garbage while permitting trailing whitespace, calling `receipt.Validate()`, and always returning `SettlementReceipt{}` with a descriptive error on any failure without discarding errors via `_` (REQ-7 through REQ-10).

## Phase 3: Unit Test Suite (`settle/receipt_test.go`)

- [x] 3.1 Create `settle/receipt_test.go` and implement table-driven `TestSettlementReceiptValidate` covering valid receipts, boundary values (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`), and invalid cases (empty or 129-byte `TxID`/`AccountID`, zero/negative `AmountCents`, `FeeBps < 0` or `> 10_000`).
- [x] 3.2 Implement table-driven `TestSettlementReceiptNetCents` covering standard fee calculations (`10000` cents at `250` bps -> `9750`), exact integer truncation (`333` cents at `100` bps -> `330`; `1` cent at `9999` bps -> `1`), boundary fees (`0` and `10_000` bps), and large `int64` values verifying cent conservation without floating-point precision loss.
- [x] 3.3 Implement table-driven `TestDecodeSettlement` covering valid JSON payloads, trailing whitespace (`" \n\t "`), unknown JSON field rejection, trailing JSON object/number/garbage rejection, empty/whitespace-only/`null`/malformed/wrong-type JSON inputs, and structurally valid JSON failing `Validate()`, asserting zero-value `SettlementReceipt{}` on every error.

## Phase 4: Verification & Governance Check

- [x] 4.1 Run `go test -v -race ./...` and `go vet ./...` to confirm all unit tests pass cleanly with zero warnings.
- [x] 4.2 Verify adherence to `spec.md` and `design.md`: exact exported signatures, zero floating-point usage, no discarded errors via `_`, and all checklist items toggled to `- [x]` upon completion.