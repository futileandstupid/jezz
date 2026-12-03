# Tasks: `settle` Settlement Receipt Package

## 1. Package & Data Model Setup

- [x] 1.1 Create `settle/receipt.go` targeting Go 1.24+ with `package settle`, required standard library imports (`bytes`, `encoding/json`, `errors`, `fmt`, `io`), and unexported domain constants (`maxIdentifierBytes = 128`, `minFeeBps = int64(0)`, `maxFeeBps = int64(10_000)`, `bpsDenominator = int64(10_000)`).
- [x] 1.2 Define `type SettlementReceipt struct` in `settle/receipt.go` with exact fields and JSON struct tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## 2. Validation, Integer Arithmetic & Strict Decoding

- [x] 2.1 Implement `func (r SettlementReceipt) Validate() error` in `settle/receipt.go` checking `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, returning a descriptive error on the first violation or `nil` if valid.
- [x] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` in `settle/receipt.go` computing `r.AmountCents - (r.AmountCents * r.FeeBps) / bpsDenominator` using strictly exact `int64` integer arithmetic with no floating-point types.
- [x] 2.3 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `DisallowUnknownFields()`, rejecting any trailing non-whitespace tokens via `dec.Token()` and `errors.Is(err, io.EOF)`, invoking `receipt.Validate()`, wrapping errors with `%w`, never discarding errors via `_`, and returning `SettlementReceipt{}` on any error.

## 3. Unit Testing

- [x] 3.1 Create `settle/receipt_test.go` and implement table-driven `TestSettlementReceiptValidate` covering nominal valid receipts, boundary valid values (`len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`), and invalid cases (empty or 129-byte `TxID`/`AccountID`, `AmountCents == 0` and `-50`, `FeeBps == -1` and `10_001`).
- [x] 3.2 Implement table-driven `TestSettlementReceiptNetCents` in `settle/receipt_test.go` verifying exact integer calculation for nominal (`10000`, `250` -> `9750`), zero fee (`12345`, `0` -> `12345`), full fee (`12345`, `10_000` -> `0`), and fractional truncation (`1001`, `333` -> `968`).
- [x] 3.3 Implement table-driven `TestDecodeSettlement` in `settle/receipt_test.go` covering valid single JSON objects (with field and `NetCents()` assertions), valid objects with trailing spaces/newlines, trailing second JSON objects, trailing non-JSON text, unknown JSON fields, empty/truncated/malformed/wrong-type/`null` payloads, and structurally valid payloads failing `Validate()`, asserting zero `SettlementReceipt{}` and non-nil error on every failure.

## 4. Verification

- [x] 4.1 Run `go test -v ./...` and `go vet ./...` to confirm all tests pass, verify exact signature conformance with `spec.md` and `design.md`, and verify no discarded errors or floating-point operations exist in `settle/receipt.go`.
