# Tasks: Settlement Receipt (`settle`)

## Phase 1: Package Setup & Data Model

- [x] 1.1 Create `settle/receipt.go` targeting Go 1.24+ with `package settle`, standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), and unexported constants `maxIdentifierBytes = 128` and `bpsDenominator = int64(10_000)`.
- [x] 1.2 Define the `SettlementReceipt` struct in `settle/receipt.go` with `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## Phase 2: Validation, Calculation & Strict Decoding

- [x] 2.1 Implement `(r SettlementReceipt) Validate() error` in `settle/receipt.go` to enforce `len(TxID)` in `1..128` bytes, `len(AccountID)` in `1..128` bytes, `AmountCents > 0`, and `0 <= FeeBps <= bpsDenominator`, returning descriptive errors via early returns.
- [x] 2.2 Implement `(r SettlementReceipt) NetCents() int64` in `settle/receipt.go` using exact `int64` arithmetic (`r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator`) without floating-point operations.
- [x] 2.3 Implement `DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, primary `Decode(&r)`, secondary `Decode(&trailing)` checking `errors.Is(err, io.EOF)` to reject trailing tokens/garbage while allowing trailing whitespace, and post-decode `r.Validate()`.

## Phase 3: Unit Tests & Verification

- [x] 3.1 Create `settle/receipt_test.go` with table-driven tests for `DecodeSettlement` covering valid JSON decoding, trailing whitespace acceptance, empty input, malformed JSON, type mismatches, unknown JSON fields (`"extra":true`), trailing JSON tokens (`{"extra":1}`), and trailing non-JSON garbage.
- [x] 3.2 Add table-driven tests in `settle/receipt_test.go` for `SettlementReceipt.Validate()` covering `TxID` and `AccountID` boundary lengths (`0`, `1`, `128`, `129`), `AmountCents` boundaries (`-100`, `0`, `1`), and `FeeBps` boundaries (`-1`, `0`, `10000`, `10001`), plus post-decode validation failures in `DecodeSettlement`.
- [x] 3.3 Add table-driven tests in `settle/receipt_test.go` for `SettlementReceipt.NetCents()` verifying standard calculation (`10000` at `250` bps -> `9750`), exact integer truncation (`1001` at `333` bps -> `968`), zero fee (`5000` at `0` bps -> `5000`), and full fee (`5000` at `10000` bps -> `0`).
- [x] 3.4 Run `go test -v ./settle/...` and `go vet ./settle/...` to confirm all tests pass cleanly without skipped or relaxed assertions.
