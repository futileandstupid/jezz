# Tasks: Go Package `settle` (`SettlementReceipt`)

## 1. Domain Model & Core Package Setup

- [ ] 1.1 Create `settle/receipt.go` with `package settle` (targeting Go 1.24+) and package-level constants `maxIdentifierLen = 128` and `basisPointsScale = 10_000`.
- [ ] 1.2 Define the `SettlementReceipt` struct in `settle/receipt.go` with exact fields and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

## 2. Validation & Exact Integer Arithmetic

- [ ] 2.1 Implement `func (r SettlementReceipt) Validate() error` in `settle/receipt.go` using sequential early returns to enforce:
  - `1 <= len(r.TxID) <= 128` (REQ-1)
  - `1 <= len(r.AccountID) <= 128` (REQ-1)
  - `r.AmountCents > 0` (REQ-2)
  - `0 <= r.FeeBps <= 10_000` (REQ-3)
  - Return descriptive non-nil errors on failure and `nil` when all checks pass (REQ-4).
- [ ] 2.2 Implement `func (r SettlementReceipt) NetCents() int64` in `settle/receipt.go` using exact `int64` integer arithmetic (`r.AmountCents - (r.AmountCents * r.FeeBps) / basisPointsScale`) with zero floating-point operations (REQ-5).

## 3. Strict JSON Ingestion Boundary

- [ ] 3.1 Implement `func DecodeSettlement(raw []byte) (SettlementReceipt, error)` in `settle/receipt.go` using `json.NewDecoder(bytes.NewReader(raw))` with `dec.DisallowUnknownFields()` (REQ-6).
- [ ] 3.2 Add trailing-token and trailing-garbage rejection in `DecodeSettlement` by performing a second `dec.Decode(&trailing)` call and verifying `errors.Is(err, io.EOF)` (REQ-7).
- [ ] 3.3 Invoke `receipt.Validate()` after successful single-object decoding in `DecodeSettlement`, returning any validation error without discarding errors via `_` (REQ-8).

## 4. Unit Testing (`settle/receipt_test.go`)

- [ ] 4.1 Create `settle/receipt_test.go` (`package settle`) with table-driven tests for `DecodeSettlement` covering valid JSON payloads (e.g., `amount_cents: 10000, fee_bps: 250` -> `NetCents() == 9750`), trailing whitespace acceptance, unknown JSON field rejection, trailing JSON token/garbage rejection, and empty/`nil`/malformed JSON rejection.
- [ ] 4.2 Add table-driven tests in `settle/receipt_test.go` for `Validate()` covering empty and 129-byte `TxID`/`AccountID` rejections, non-positive `AmountCents` (`0`, `-500`) rejections, out-of-range `FeeBps` (`-1`, `10_001`) rejections, and valid boundary acceptance (128-byte identifiers, `AmountCents = 1`, `FeeBps = 0`, `FeeBps = 10_000`).
- [ ] 4.3 Add unit tests in `settle/receipt_test.go` for `NetCents()` verifying exact integer truncation and boundary cases (`FeeBps = 0` -> `NetCents() == AmountCents`, `FeeBps = 10_000` -> `NetCents() == 0`).

## 5. Verification

- [ ] 5.1 Run `go test -v ./settle/...` and `go vet ./settle/...` to verify all unit tests pass with zero warnings or discarded errors.
