# design.md
# Design: Settlement Receipt (`settle`)

## 1. Architecture & Module Layout

- **Target Runtime**: Go 1.24+
- **Package**: `settle`
- **Files**:
  - `settle/receipt.go` — Data model (`SettlementReceipt`), strict JSON decoder (`DecodeSettlement`), domain validator (`Validate`), and exact integer net calculation (`NetCents`).
  - `settle/receipt_test.go` — Table-driven unit tests covering all EARS requirements and acceptance scenarios.

The package has no external dependencies outside the Go standard library (`bytes`, `encoding/json`, `errors`, `fmt`, `io`). Responsibilities are cleanly separated:
1. **Ingestion (`DecodeSettlement`)**: Strictly parses JSON bytes into `SettlementReceipt` without invoking domain validation.
2. **Validation (`Validate`)**: Enforces identifier bounds, positive amount, and basis-point fee invariants.
3. **Calculation (`NetCents`)**: Computes net settlement cents using pure `int64` arithmetic.

## 2. Exact Public Types & Function Signatures

```go
package settle

type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

func (r SettlementReceipt) Validate() error
func (r SettlementReceipt) NetCents() int64
func DecodeSettlement(raw []byte) (SettlementReceipt, error)
```

## 3. Constants & Error Definitions

Package-level constants and sentinel/descriptive errors keep validation rules explicit and testable:

- `maxIDLength = 128` — Maximum allowed byte length for `TxID` and `AccountID`.
- `bpsDenominator = int64(10_000)` — Basis points denominator (100% = 10,000 bps).

Errors returned by `DecodeSettlement` and `Validate` are explicit non-nil `error` values (wrapped with context via `fmt.Errorf` where appropriate). No errors are ever discarded via `_`.

## 4. Algorithms & Control Flow

### 4.1 `DecodeSettlement(raw []byte) (SettlementReceipt, error)` (REQ-1, REQ-2, REQ-3, REQ-9)

1. Create a `bytes.NewReader(raw)` and initialize `dec := json.NewDecoder(reader)`.
2. Configure `dec.DisallowUnknownFields()` so any unexpected JSON key fails decoding.
3. Decode into `var receipt SettlementReceipt`:
   - If `err := dec.Decode(&receipt); err != nil`, return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)`.
   - This handles empty input (`io.EOF`), malformed JSON syntax, type mismatches, and unknown fields.
4. Check for trailing non-whitespace tokens:
   - Attempt a second decode into `var trailing any`: `err := dec.Decode(&trailing)`.
   - If `err == nil`, a second JSON value exists after the primary object; return `SettlementReceipt{}, errors.New("unexpected trailing token after settlement receipt")`.
   - If `!errors.Is(err, io.EOF)`, malformed trailing data exists; return `SettlementReceipt{}, fmt.Errorf("trailing token after settlement receipt: %w", err)`.
   - If `errors.Is(err, io.EOF)`, only optional whitespace remained after the primary JSON value.
5. Return `receipt, nil`.

### 4.2 `(r SettlementReceipt) Validate() error` (REQ-4, REQ-5, REQ-6, REQ-7, REQ-9)

Uses sequential early-return guard clauses:

1. **TxID check**: If `r.TxID == "" || len(r.TxID) > maxIDLength`, return an explicit `error` (e.g., `fmt.Errorf("invalid tx_id length %d: must be between 1 and %d", len(r.TxID), maxIDLength)`).
2. **AccountID check**: If `r.AccountID == "" || len(r.AccountID) > maxIDLength`, return an explicit `error` (e.g., `fmt.Errorf("invalid account_id length %d: must be between 1 and %d", len(r.AccountID), maxIDLength)`).
3. **AmountCents check**: If `r.AmountCents <= 0`, return an explicit `error` (e.g., `fmt.Errorf("invalid amount_cents %d: must be positive", r.AmountCents)`).
4. **FeeBps check**: If `r.FeeBps < 0 || r.FeeBps > bpsDenominator`, return an explicit `error` (e.g., `fmt.Errorf("invalid fee_bps %d: must be between 0 and %d", r.FeeBps, bpsDenominator)`).
5. Return `nil`.

### 4.3 `(r SettlementReceipt) NetCents() int64` (REQ-8)

Computes exact integer net settlement cents without floating-point conversion:

```go
feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
return r.AmountCents - feeCents
```

- Integer division truncates toward zero (e.g., for `AmountCents = 1001` and `FeeBps = 250`: `(1001 * 250) / 10_000 = 250_250 / 10_000 = 25`, yielding `1001 - 25 = 976`).
- Boundary behavior: `FeeBps = 0` yields `r.AmountCents`; `FeeBps = 10_000` yields `0`.

## 5. Error-Handling Behavior

- Every error from `json.NewDecoder.Decode` is inspected and returned with context.
- No `_` blank identifier is used to ignore returned errors.
- `DecodeSettlement` and `Validate` remain decoupled so callers can inspect decoded fields or test decoding and domain validation independently.

## 6. Verification Plan (`settle/receipt_test.go`)

Table-driven tests using Go's `testing` package:

1. **`TestDecodeSettlement`**:
   - Valid payload (`tx_001`, `acct_123`, `10000`, `250`) succeeds and populates all fields.
   - Valid payload with trailing whitespace succeeds.
   - Unknown JSON field (`"extra":true`) returns an error.
   - Trailing valid JSON object (`{...} {...}`) returns an error.
   - Trailing invalid tokens (`{...} garbage`) returns an error.
   - Empty byte slice, nil slice, truncated JSON, and wrong field types (e.g., string for `amount_cents`) return errors.
2. **`TestSettlementReceiptValidate`**:
   - Valid receipt and boundary lengths (`len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`) return `nil`.
   - Empty `TxID` / `AccountID` and length `129` return errors.
   - `AmountCents == 0` and `AmountCents == -100` return errors.
   - `FeeBps == -1` and `FeeBps == 10_001` return errors.
3. **`TestSettlementReceiptNetCents`**:
   - Standard case: `AmountCents = 10000, FeeBps = 250` -> `9750`.
   - Truncation case: `AmountCents = 1001, FeeBps = 250` -> `976`.
   - Boundary cases: `AmountCents = 1, FeeBps = 0` -> `1`; `AmountCents = 1, FeeBps = 10_000` -> `0`.
