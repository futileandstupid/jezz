# Design Document: `settle` Settlement Receipt Package

## 1. Architecture & Package Layout

The `settle` package is a self-contained, zero-external-dependency Go 1.24+ package designed for strict JSON ingestion, domain validation, and exact integer settlement arithmetic.

### File Layout
- `settle/receipt.go` — Public data model (`SettlementReceipt`), validation logic (`Validate`), exact integer net computation (`NetCents`), and strict JSON decoder (`DecodeSettlement`).
- `settle/receipt_test.go` — Table-driven `go test` unit test suite covering nominal flows, boundary conditions, malformed inputs, unknown fields, trailing tokens, and exact integer arithmetic.

### Standard Library Dependencies
- `bytes` — `bytes.NewReader` to stream raw JSON payloads into `json.Decoder`.
- `encoding/json` — `json.NewDecoder` with `DisallowUnknownFields()` and `Token()` for strict single-object decoding.
- `errors` — `errors.Is` for `io.EOF` detection.
- `fmt` — Descriptive error formatting and `%w` error wrapping.
- `io` — `io.EOF` sentinel for verifying absence of trailing tokens.

### Module Responsibilities & Data Flow
```text
raw []byte
   |
   v
DecodeSettlement(raw)
   |-- 1. json.NewDecoder(bytes.NewReader(raw)) + DisallowUnknownFields()
   |-- 2. dec.Decode(&receipt)          --> error? return SettlementReceipt{}, err
   |-- 3. dec.Token() == io.EOF check   --> not io.EOF? return SettlementReceipt{}, err
   `-- 4. receipt.Validate()            --> error? return SettlementReceipt{}, err
   |
   v
SettlementReceipt (validated)
   `-- receipt.NetCents()               --> exact int64 net settlement cents
```

---

## 2. Exact Public API Definitions

All public identifiers, types, struct fields, JSON tags, and method/function signatures match `spec.md` verbatim:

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

### Internal Constants
Unexported package constants centralize domain invariants and avoid magic numbers:

```go
const (
	maxIdentifierBytes = 128
	minFeeBps          = int64(0)
	maxFeeBps          = int64(10_000)
	bpsDenominator     = int64(10_000)
)
```

---

## 3. Algorithms & Implementation Details

### 3.1 `Validate() error`
Validates all domain invariants on a `SettlementReceipt` in deterministic field order and returns the first descriptive error encountered, or `nil` if all checks pass:

1. **Transaction ID (`TxID`)**:
   - Reject if `len(r.TxID) == 0 || len(r.TxID) > maxIdentifierBytes` (byte length check per `len(TxID)`).
   - Return descriptive error: `fmt.Errorf("tx_id length must be between 1 and %d bytes, got %d", maxIdentifierBytes, len(r.TxID))`.
2. **Account ID (`AccountID`)**:
   - Reject if `len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierBytes`.
   - Return descriptive error: `fmt.Errorf("account_id length must be between 1 and %d bytes, got %d", maxIdentifierBytes, len(r.AccountID))`.
3. **Amount (`AmountCents`)**:
   - Reject if `r.AmountCents <= 0`.
   - Return descriptive error: `fmt.Errorf("amount_cents must be positive, got %d", r.AmountCents)`.
4. **Fee Basis Points (`FeeBps`)**:
   - Reject if `r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps`.
   - Return descriptive error: `fmt.Errorf("fee_bps must be between %d and %d, got %d", minFeeBps, maxFeeBps, r.FeeBps)`.
5. **Success**:
   - Return `nil`.

### 3.2 `NetCents() int64`
Computes the net settlement amount strictly in `int64` integer arithmetic with zero floating-point operations:

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- **Conservation & Precision**: Uses Go's exact `int64` multiplication and integer division (`/`), matching `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000`.
- **No Floating Point**: Neither `float32` nor `float64` is used anywhere in the package.
- **Boundary Behavior**:
  - `FeeBps == 0` yields `feeCents == 0` and `NetCents() == r.AmountCents`.
  - `FeeBps == 10_000` yields `feeCents == r.AmountCents` and `NetCents() == 0`.
  - Fractional fee cents (e.g., `AmountCents == 1001`, `FeeBps == 333` -> `333333 / 10000 == 33`) truncate via integer division, yielding `1001 - 33 == 968`.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`
Performs strict single-object JSON decoding followed by domain validation:

1. **Initialize Strict Decoder**:
   - `dec := json.NewDecoder(bytes.NewReader(raw))`
   - `dec.DisallowUnknownFields()`
2. **Decode Primary Value**:
   - Declare `var receipt SettlementReceipt`.
   - Call `if err := dec.Decode(&receipt); err != nil`:
     - Return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)`.
   - This catches empty input (`io.EOF`), malformed/truncated JSON, wrong JSON types, and any undeclared fields.
   - *Note on JSON `null`*: If `raw` is `null`, `json.Decoder.Decode` succeeds leaving `receipt` as the zero value, which is then immediately rejected by `receipt.Validate()` because `TxID` is empty.
3. **Reject Trailing Tokens (Allowing Trailing Whitespace)**:
   - Call `tok, err := dec.Token()`.
   - If `!errors.Is(err, io.EOF)`:
     - If `err != nil`: trailing malformed bytes exist; return `SettlementReceipt{}, fmt.Errorf("unexpected trailing data in settlement receipt: %w", err)`.
     - If `err == nil`: a second JSON value/token (`tok`) exists; return `SettlementReceipt{}, fmt.Errorf("unexpected trailing JSON token %v after settlement receipt", tok)`.
   - `dec.Token()` automatically skips JSON whitespace (`' '`, `'\t'`, `'\r'`, `'\n'`) and returns `io.EOF` if and only if no further tokens remain.
4. **Domain Validation**:
   - Call `if err := receipt.Validate(); err != nil`:
     - Return `SettlementReceipt{}, err`.
5. **Return Validated Receipt**:
   - Return `receipt, nil`.

---

## 4. Error-Handling Contract

| Failure Condition | Function | Returned Value | Error Behavior |
| :--- | :--- | :--- | :--- |
| Empty `raw` (`[]byte{}`) | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped `io.EOF` error |
| Malformed / truncated JSON | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped JSON syntax error |
| Wrong field type (e.g., string for `amount_cents`) | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped `json.UnmarshalTypeError` |
| Unknown JSON field | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped unknown-field error from `DisallowUnknownFields()` |
| Trailing JSON value or garbage text | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil descriptive trailing-token/data error |
| `len(TxID) == 0` or `> 128` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (from Decode) | Non-nil descriptive length error |
| `len(AccountID) == 0` or `> 128` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (from Decode) | Non-nil descriptive length error |
| `AmountCents <= 0` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (from Decode) | Non-nil descriptive amount error |
| `FeeBps < 0` or `> 10_000` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (from Decode) | Non-nil descriptive fee_bps error |

### Error Propagation Rules
- No error is ever discarded with `_`.
- `DecodeSettlement` always returns the zero `SettlementReceipt{}` whenever `err != nil`.
- Underlying `encoding/json` errors are preserved via `%w` so callers can inspect them with `errors.Is` / `errors.As`.

---

## 5. Verification Strategy (`settle/receipt_test.go`)

Unit tests in `settle/receipt_test.go` will be organized into focused table-driven tests executed via `go test ./...`:

1. **`TestSettlementReceiptValidate`**:
   - Valid nominal receipt.
   - Boundary valid receipt (`len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0` and `FeeBps == 10_000`).
   - Invalid `TxID`: empty (`""`), 129 bytes.
   - Invalid `AccountID`: empty (`""`), 129 bytes.
   - Invalid `AmountCents`: `0`, `-50`.
   - Invalid `FeeBps`: `-1`, `10_001`.
2. **`TestSettlementReceiptNetCents`**:
   - Nominal case: `AmountCents: 10000, FeeBps: 250` -> `9750`.
   - Zero fee: `AmountCents: 12345, FeeBps: 0` -> `12345`.
   - Full fee (100%): `AmountCents: 12345, FeeBps: 10_000` -> `0`.
   - Non-divisible integer truncation: `AmountCents: 1001, FeeBps: 333` -> `968`.
3. **`TestDecodeSettlement`**:
   - Valid single JSON object -> populates all fields, `err == nil`, matches expected `NetCents()`.
   - Valid JSON object with trailing spaces and newlines -> succeeds (`err == nil`).
   - Trailing second JSON object (`{...}{"extra":1}`) -> fails with zero struct and non-nil error.
   - Trailing non-JSON text (`{...} trailing`) -> fails with zero struct and non-nil error.
   - Unknown JSON field (`"currency":"USD"`) -> fails with zero struct and non-nil error.
   - Empty payload (`[]byte{}`), truncated JSON (`{"tx_id":`), wrong field type (`"amount_cents":"100"`), and `null` -> fail with zero struct and non-nil error.
   - Structurally valid JSON that violates domain validation (e.g., `amount_cents: 0`, `fee_bps: 10001`, empty `tx_id`) -> fails with zero struct and non-nil error.
