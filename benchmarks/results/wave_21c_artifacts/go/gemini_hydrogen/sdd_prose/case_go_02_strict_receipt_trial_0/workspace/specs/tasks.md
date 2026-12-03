# Tasks: `settle` Package

## Phase 1: Package & Core Implementation (`settle/receipt.go`)

- [x] 1.1 Create `settle/receipt.go` with `package settle`, standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), and internal constants `maxIDLength = 128` and `bpsDenominator = 10_000`.
- [x] 1.2 Define the `SettlementReceipt` struct with exact exported fields and JSON tags (`TxID string` with `json:"tx_id"`, `AccountID string` with `json:"account_id"`, `AmountCents int64` with `json:"amount_cents"`, and `FeeBps int64` with `json:"fee_bps"`).
- [x] 1.3 Implement `(r SettlementReceipt) Validate() error` to enforce `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000` with descriptive error messages and early returns (REQ-4, REQ-5, REQ-6).
- [x] 1.4 Implement `(r SettlementReceipt) NetCents() int64` using exact `int64` integer arithmetic `r.AmountCents - (r.AmountCents*r.FeeBps)/bpsDenominator` without floating-point operations (REQ-7).
- [x] 1.5 Implement `DecodeSettlement(raw []byte) (SettlementReceipt, error)` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, checking `dec.Token()` for `io.EOF` to reject trailing JSON tokens or non-whitespace data, and invoking `receipt.Validate()` before returning (REQ-1, REQ-2, REQ-3).

## Phase 2: Unit Testing & Verification (`settle/receipt_test.go`)

- [x] 2.1 Create `settle/receipt_test.go` with table-driven `t.Run` tests for valid `DecodeSettlement` payloads (including trailing whitespace) and expected `NetCents()` results (REQ-1, REQ-7, REQ-8).
- [x] 2.2 Add unit tests for strict JSON decoding failures in `DecodeSettlement`: unknown JSON fields, malformed JSON syntax, empty input, wrong field types, trailing JSON tokens (`{...} {}`), and trailing non-whitespace bytes (REQ-1, REQ-2, REQ-8).
- [x] 2.3 Add unit tests for `Validate()` and post-decode validation boundaries: empty (`0`) and oversized (`129`) `TxID`/`AccountID`, valid boundary lengths (`1` and `128`), non-positive `AmountCents` (`0`, `-100`) vs `1`, and out-of-range `FeeBps` (`-1`, `10_001`) vs boundaries (`0`, `10_000`) (REQ-3, REQ-4, REQ-5, REQ-6, REQ-8).
- [x] 2.4 Add unit tests for exact integer arithmetic in `NetCents()`, verifying truncation (`AmountCents: 101, FeeBps: 250` -> `99`), zero fee (`FeeBps: 0`), and full fee (`FeeBps: 10_000`) (REQ-7, REQ-8).
- [x] 2.5 Run `go test ./settle/...` and `go vet ./settle/...` to verify all tests pass with no errors or warnings (REQ-8).
