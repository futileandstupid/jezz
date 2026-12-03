# Tasks: Settlement Receipt (`settle`)

## Phase 1: Core Package Implementation (`settle/receipt.go`)

- [x] 1.1 Create `settle/receipt.go` with package `settle`, standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), domain constants (`maxIdentifierBytes = 128`, `minFeeBps = 0`, `maxFeeBps = 10_000`, `bpsDenominator = 10_000`), and the `SettlementReceipt` struct (`TxID`, `AccountID`, `AmountCents`, `FeeBps` with exact JSON tags).
- [x] 1.2 Implement `(r SettlementReceipt) Validate() error` in `settle/receipt.go` to enforce `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, returning descriptive `fmt.Errorf` errors on violation and `nil` on success.
- [x] 1.3 Implement `(r SettlementReceipt) NetCents() int64` in `settle/receipt.go` using exclusively `int64` integer arithmetic (`r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator`) with zero floating-point operations.
- [x] 1.4 Implement `DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, trailing-token rejection via a second `Decode` checking `!errors.Is(err, io.EOF)`, `r.Validate()` enforcement, and explicit error propagation without discarding errors via `_`.

## Phase 2: Unit Tests & Verification (`settle/receipt_test.go`)

- [x] 2.1 Create `settle/receipt_test.go` with table-driven `TestDecodeSettlement` covering valid payloads (with and without surrounding whitespace), unknown-field rejection (`"extra": true`), empty/whitespace-only/malformed/type-mismatched JSON, trailing JSON values or text (`{...} {}`, `{...} trailing`), and structurally valid JSON failing `Validate()`.
- [x] 2.2 Add table-driven `TestSettlementReceiptValidate` in `settle/receipt_test.go` verifying boundary values for `TxID` and `AccountID` lengths (`0`, `1`, `128`, `129`), `AmountCents` (`-1`, `0`, `1`), and `FeeBps` (`-1`, `0`, `10_000`, `10_001`).
- [x] 2.3 Add table-driven `TestSettlementReceiptNetCents` in `settle/receipt_test.go` verifying exact integer truncation (`AmountCents: 10005`, `FeeBps: 250` -> `9755`), zero fee (`FeeBps: 0` -> `AmountCents`), full fee (`FeeBps: 10_000` -> `0`), and small amounts where fee truncates to `0` (`AmountCents: 1`, `FeeBps: 250` -> `1`).
- [x] 2.4 Execute `go test ./...` to verify all unit tests pass and confirm no errors are discarded via `_`.