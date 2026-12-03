# Tasks: Settlement Receipt Package (`settle`)

## 1. Package Scaffolding & Domain Types (`settle/receipt.go`)

- [x] 1.1 Create `settle/receipt.go` in package `settle` with standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`) and unexported domain constants (`maxIdentifierBytes = 128`, `maxFeeBps = 10_000`, `bpsDenominator = 10_000`).
- [x] 1.2 Define the exported `SettlementReceipt` struct with exact field names, types, and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## 2. Validation & Exact Integer Arithmetic (`settle/receipt.go`)

- [x] 2.1 Implement `func (r SettlementReceipt) Validate() error` enforcing `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, returning descriptive `fmt.Errorf` errors for each violated constraint and `nil` when valid (REQ-VAL-01 through REQ-VAL-05).
- [x] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` computing `feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator` and returning `r.AmountCents - feeCents` strictly using `int64` arithmetic without any `float32` or `float64` operations (REQ-NET-01, REQ-NET-02).

## 3. Hardened JSON Decoding (`settle/receipt.go`)

- [x] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` using `json.NewDecoder(bytes.NewReader(raw))` with `dec.DisallowUnknownFields()` enabled before calling `dec.Decode(&receipt)`, returning `SettlementReceipt{}` and a wrapped error on empty input, malformed JSON, wrong field types, or unknown JSON properties (REQ-DEC-01 through REQ-DEC-03).
- [x] 3.2 Add trailing-token rejection after the primary decode by calling `tok, err := dec.Token()`: reject any non-EOF result (both `err == nil` for extra JSON tokens and `!errors.Is(err, io.EOF)` for trailing non-JSON garbage) while allowing trailing whitespace that yields `io.EOF`, without discarding any error or token via `_` (REQ-DEC-04, REQ-QUAL-01).
- [x] 3.3 Invoke `receipt.Validate()` after successful decoding and trailing-token checks; return `SettlementReceipt{}, err` if validation fails (including for JSON `null`), or `receipt, nil` on full success (REQ-DEC-05, REQ-DEC-06).

## 4. Table-Driven Unit Tests (`settle/receipt_test.go`)

- [x] 4.1 Create `settle/receipt_test.go` and implement `TestSettlementReceiptValidate` covering nominal valid receipts, boundary valid values (`len(TxID)`/`len(AccountID)` of `1` and `128`, `AmountCents == 1`, `FeeBps == 0` and `10_000`), and invalid cases (empty or 129-byte `TxID`/`AccountID`, `AmountCents` of `0`, `-1`, `-500`, and `FeeBps` of `-1`, `10_001`).
- [x] 4.2 Implement `TestSettlementReceiptNetCents` covering nominal exact calculation (`100_000` at `250` bps -> `97_500`), zero fee (`1` at `0` bps -> `1`), full fee (`1` at `10_000` bps -> `0`), integer fee truncation (`101` at `333` bps -> `98`), and sub-cent truncation (`1` at `9_999` bps -> `1`).
- [x] 4.3 Implement `TestDecodeSettlement` covering valid compact JSON, valid JSON with trailing whitespace/newline (` \n`), unknown fields (`"extra": true`), concatenated JSON objects, trailing non-JSON garbage, trailing JSON primitives (`null`), empty and whitespace-only inputs, malformed JSON, wrong field types, JSON `null`, and syntactically valid JSON failing `Validate()` (`"amount_cents": 0`), asserting `receipt == (SettlementReceipt{})` and `err != nil` on every error case.

## 5. Verification & Governance Compliance

- [x] 5.1 Audit `settle/receipt.go` and `settle/receipt_test.go` to confirm exact API signature parity with `spec.md`, zero floating-point usage (`float32`/`float64`), and zero discarded errors via `_`.
- [x] 5.2 Run `go vet ./...` and `go test -v -race ./...` and verify all static checks and table-driven unit tests pass.