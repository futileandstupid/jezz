# Design Document: `settle` Settlement Receipt Package (`design.md`)

## 1. Architecture & Package Layout

The `settle` package is a cohesive, dependency-free Go 1.24+ package responsible for decoding, validating, and computing exact net settlement amounts for financial settlement receipts.

### File Layout
- `settle/receipt.go`: Exported data model (`SettlementReceipt`), domain validation (`Validate`), exact integer net-settlement calculation (`NetCents`), and strict JSON decoding (`DecodeSettlement`).
- `settle/receipt_test.go`: Table-driven Go unit tests covering normal flows, boundary conditions, exact integer arithmetic, malformed/tampered JSON inputs, and error contracts.

### Standard Library Dependencies
- `bytes`: Wraps `raw []byte` in a `*bytes.Reader` for streaming JSON decoding.
- `encoding/json`: Provides `json.Decoder` with `DisallowUnknownFields()`.
- `errors`: Supports `errors.Is(err, io.EOF)` for trailing-token verification.
- `fmt`: Constructs descriptive, wrapped error values.
- `io`: Supplies `io.EOF` sentinel for strict end-of-stream checks.

No third-party dependencies or floating-point types (`float32`, `float64`) are used.

---

## 2. Public API & Constants

### Exported Types, Methods, and Functions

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

### Package-Private Constants

```go
const (
	maxIDBytes     = 128
	minFeeBps      = 0
	maxFeeBps      = 10_000
	bpsDenominator = 10_000
)
```

---

## 3. Detailed Algorithms & Control Flow

### 3.1 Domain Validation: `(r SettlementReceipt) Validate() error`

Validates all structural and numeric invariants in deterministic order, returning the first descriptive error encountered:

1. **`TxID` byte length** (`REQ-VAL-01`): If `len(r.TxID) == 0 || len(r.TxID) > maxIDBytes`, return an error describing the invalid `tx_id` length (must be between 1 and 128 bytes).
2. **`AccountID` byte length** (`REQ-VAL-02`): If `len(r.AccountID) == 0 || len(r.AccountID) > maxIDBytes`, return an error describing the invalid `account_id` length (must be between 1 and 128 bytes).
3. **Positive amount** (`REQ-VAL-03`): If `r.AmountCents <= 0`, return an error stating `amount_cents` must be positive.
4. **Basis-point bounds** (`REQ-VAL-04`): If `r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps`, return an error stating `fee_bps` must be in `[0, 10000]`.
5. **Success** (`REQ-VAL-05`): Return `nil`.

All length checks use Go's `len(string)`, which measures exact byte length as required by `REQ-VAL-01` and `REQ-VAL-02`.

### 3.2 Exact Net Settlement Calculation: `(r SettlementReceipt) NetCents() int64`

Computes the net settlement amount strictly using `int64` arithmetic (`REQ-NET-01` through `REQ-NET-03`, Article III):

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- **Zero floating-point operations**: Both multiplication and division execute in `int64`, truncating fractional fee cents toward zero deterministically.
- **Conservation**: `NetCents() + feeCents == r.AmountCents` holds identically for all valid receipts.
- **Boundary behavior**:
  - `FeeBps == 0` yields `feeCents == 0` and returns `r.AmountCents`.
  - `FeeBps == 10_000` yields `feeCents == r.AmountCents` and returns `0`.
  - Example non-divisible input: `AmountCents = 1001`, `FeeBps = 333` yields `(1001 * 333) / 10_000 = 333333 / 10_000 = 33`, returning `1001 - 33 = 968`.

### 3.3 Strict JSON Decoding: `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Decodes a single JSON object into a validated `SettlementReceipt` while rejecting unknown fields, trailing tokens, malformed payloads, and invalid domain values (`REQ-DEC-01` through `REQ-DEC-06`):

1. **Decoder setup**:
   ```go
   dec := json.NewDecoder(bytes.NewReader(raw))
   dec.DisallowUnknownFields()
   ```
2. **Primary decode**:
   ```go
   var receipt SettlementReceipt
   if err := dec.Decode(&receipt); err != nil {
       return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
   }
   ```
   - Rejects empty input (`io.EOF`), whitespace-only input, malformed JSON, type mismatches, and unknown JSON keys.
3. **Trailing token rejection**:
   ```go
   var trailing any
   if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
       if err != nil {
           return SettlementReceipt{}, fmt.Errorf("trailing data after settlement receipt: %w", err)
       }
       return SettlementReceipt{}, errors.New("unexpected trailing JSON value after settlement receipt")
   }
   ```
   - `json.Decoder` skips benign trailing whitespace (`' '`, `'\t'`, `'\n'`, `'\r'`) and returns `io.EOF` when no further tokens exist (`REQ-DEC-06`).
   - Any second JSON value (`err == nil`) or trailing non-JSON garbage (`err != nil && !errors.Is(err, io.EOF)`) is rejected (`REQ-DEC-03`).
4. **Domain validation**:
   ```go
   if err := receipt.Validate(); err != nil {
       return SettlementReceipt{}, fmt.Errorf("validate settlement receipt: %w", err)
   }
   ```
   - Also catches valid JSON literals like `null` or `{}` that decode into a zero `SettlementReceipt`.
5. **Return**:
   ```go
   return receipt, nil
   ```

---

## 4. Error Handling & Invariants

| Failure Condition | Function | Returned Value | Error Behavior |
|---|---|---|---|
| `len(TxID) == 0` or `> 128` | `Validate` | N/A | Non-nil descriptive error |
| `len(AccountID) == 0` or `> 128` | `Validate` | N/A | Non-nil descriptive error |
| `AmountCents <= 0` | `Validate` | N/A | Non-nil descriptive error |
| `FeeBps < 0` or `> 10_000` | `Validate` | N/A | Non-nil descriptive error |
| Empty / whitespace / malformed JSON | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped decode error |
| Unknown JSON field | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped decode error from `DisallowUnknownFields()` |
| Trailing JSON object or garbage bytes | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil trailing-data error |
| Decoded receipt fails `Validate()` | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped validation error |

- **No ignored errors**: Every error return is checked and propagated explicitly without `_` discards (Article II, `REQ-QUAL-01`).
- **Zero-value safety**: Every error path in `DecodeSettlement` explicitly returns `SettlementReceipt{}` so callers cannot accidentally consume partially decoded data.

---

## 5. Verification Plan (`settle/receipt_test.go`)

Unit tests will be structured as table-driven `testing.T` suites executed via `go test ./...`:

1. **`TestSettlementReceiptValidate`**:
   - Valid standard receipt, 1-byte IDs, 128-byte IDs, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`.
   - Invalid empty `TxID`, 129-byte `TxID`, empty `AccountID`, 129-byte `AccountID`, `AmountCents == 0`, `AmountCents == -100`, `FeeBps == -1`, `FeeBps == 10_001`.
2. **`TestSettlementReceiptNetCents`**:
   - Standard calculation (`10000`, `250` -> `9750`).
   - Non-divisible integer truncation (`1001`, `333` -> `968`).
   - Zero fee (`5000`, `0` -> `5000`).
   - Full fee (`5000`, `10_000` -> `0`).
   - Small amount with sub-cent fee (`1`, `50` -> `1`).
3. **`TestDecodeSettlement`**:
   - Valid payload and field-by-field equality + `NetCents()` verification.
   - Valid payload with leading and trailing whitespace (`"  \n\t "`).
   - Unknown JSON field rejection.
   - Trailing second JSON object rejection.
   - Trailing non-JSON garbage rejection.
   - Empty input, whitespace-only input, malformed JSON, and `null` input rejection.
   - Syntactically valid JSON failing domain validation (`amount_cents: 0`, out-of-range `fee_bps`, missing required fields).
   - Assertion that all error cases return the zero `SettlementReceipt{}`.
