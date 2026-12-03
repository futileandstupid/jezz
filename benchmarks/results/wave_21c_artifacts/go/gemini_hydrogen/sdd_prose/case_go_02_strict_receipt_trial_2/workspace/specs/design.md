# design.md
# Design: Settlement Receipt (`settle`)

## 1. Module Architecture & File Layout

- **Target Runtime:** Go 1.24+
- **Package:** `settle`
- **Files:**
  - `settle/receipt.go`: Public `SettlementReceipt` struct, `DecodeSettlement`, `Validate`, and `NetCents` implementations.
  - `settle/receipt_test.go`: Table-driven unit tests covering decoding, unknown-field rejection, trailing-token rejection, validation bounds, exact integer arithmetic, and error-handling paths (`go test ./...`).

### Dependencies
Standard library only:
- `bytes` (`bytes.NewReader`)
- `encoding/json` (`json.NewDecoder`, `DisallowUnknownFields`)
- `errors` (`errors.Is`)
- `fmt` (`fmt.Errorf`)
- `io` (`io.EOF`)

---

## 2. Exact Public Types, Constants, and Signatures

```go
package settle

const (
	maxIdentifierBytes = 128
	minFeeBps          = 0
	maxFeeBps          = 10_000
	bpsDenominator     = 10_000
)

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

---

## 3. Algorithms & Control Flow

### 3.1 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`
1. Create a streaming decoder over `bytes.NewReader(raw)` via `json.NewDecoder`.
2. Configure `dec.DisallowUnknownFields()` to reject any JSON key not mapped to `SettlementReceipt`.
3. Decode the primary object into `var r SettlementReceipt` via `if err := dec.Decode(&r); err != nil`.
   - Returns a wrapped descriptive error on empty/whitespace-only input (`io.EOF`), malformed JSON syntax, type mismatches, or unknown fields.
4. Verify there are no trailing tokens or extra JSON values after the primary object:
   - Call `var trailing any; err := dec.Decode(&trailing)`.
   - If `!errors.Is(err, io.EOF)`: return a descriptive error (covers both `err == nil` for a second JSON value such as `{}` and non-EOF syntax errors for trailing garbage text).
5. Call `if err := r.Validate(); err != nil` and return `SettlementReceipt{}, err` on failure.
6. Return `r, nil`.

### 3.2 `(r SettlementReceipt) Validate() error`
Checks domain invariants in sequence using early returns:
1. `TxID` length: if `len(r.TxID) == 0 || len(r.TxID) > maxIdentifierBytes`, return a descriptive error.
2. `AccountID` length: if `len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierBytes`, return a descriptive error.
3. `AmountCents` positivity: if `r.AmountCents <= 0`, return a descriptive error.
4. `FeeBps` bounds: if `r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps`, return a descriptive error.
5. Return `nil` when all constraints hold (`1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, `0 <= FeeBps <= 10_000`).

### 3.3 `(r SettlementReceipt) NetCents() int64`
Computes net settlement cents using exclusively `int64` integer arithmetic (zero floating-point operations):
```go
feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
return r.AmountCents - feeCents
```
Integer division truncates toward zero, matching `AmountCents - (AmountCents * FeeBps) / 10_000` (e.g., `10005 - (10005 * 250) / 10_000 = 10005 - 250 = 9755`).

---

## 4. Error-Handling Behavior

- **No discarded errors:** Every `error` returned by `dec.Decode` and `Validate` is inspected and propagated; `_` is never used to ignore errors.
- **Descriptive context:** Errors returned from `DecodeSettlement` and `Validate` use `fmt.Errorf` with context (e.g., wrapping decode errors with `%w`, reporting the offending field and invalid value/length).
- **Zero-value safety:** `DecodeSettlement` always returns `SettlementReceipt{}` alongside any non-nil `error`.

---

## 5. Test Plan (`settle/receipt_test.go`)

Table-driven unit tests executed via `go test ./...`:
- **Decoding (`TestDecodeSettlement`):**
  - Valid payload (`tx-100`, `acct-1`, `10000`, `250`) and valid payload with surrounding whitespace.
  - Unknown field rejection (`"extra": true`).
  - Empty input (`nil`, `[]byte{}`), whitespace-only input, malformed JSON, and field type mismatch (e.g., string for `amount_cents`).
  - Trailing tokens: second JSON object (`{...} {}`) and trailing non-JSON text (`{...} trailing`).
  - Structurally valid JSON that fails domain validation (e.g., `amount_cents: 0`).
- **Validation (`TestSettlementReceiptValidate`):**
  - `TxID` lengths `0`, `1`, `128`, `129`.
  - `AccountID` lengths `0`, `1`, `128`, `129`.
  - `AmountCents` values `-1`, `0`, `1`.
  - `FeeBps` values `-1`, `0`, `10_000`, `10_001`.
- **Net Calculation (`TestSettlementReceiptNetCents`):**
  - Exact integer truncation case (`AmountCents: 10005`, `FeeBps: 250` -> `9755`).
  - Zero fee (`FeeBps: 0` -> `AmountCents`) and full fee (`FeeBps: 10_000` -> `0`).
  - Small amount where fee truncates to `0` (e.g., `AmountCents: 1`, `FeeBps: 250` -> `1`).
