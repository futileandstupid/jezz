# design.md
# Design: Go Package `settle` (`SettlementReceipt`)

## 1. Module Architecture & File Layout

The `settle` package targets **Go 1.24+** and is organized as a self-contained package with zero external dependencies beyond the Go standard library (`bytes`, `encoding/json`, `errors`, `fmt`, `io`).

```
settle/
├── receipt.go       # Core domain model, validation, exact integer fee calculation, and strict JSON decoder
└── receipt_test.go  # Unit test suite covering all EARS requirements and boundary scenarios
```

### Responsibilities
- **`settle/receipt.go`**: Defines `SettlementReceipt`, its validation (`Validate()`), exact integer net settlement calculation (`NetCents()`), and strict JSON ingestion boundary (`DecodeSettlement(raw []byte)`).
- **`settle/receipt_test.go`**: Verifies valid decoding, unknown-field rejection, trailing-token rejection, malformed JSON handling, field validation rules, boundary values, and exact integer arithmetic.

---

## 2. Exact Public Type & Function Definitions

All package names, struct fields, JSON struct tags, and function/method signatures strictly match `spec.md`:

```go
package settle

const (
	maxIdentifierLen = 128
	basisPointsScale = 10_000
)

// SettlementReceipt represents a single monetary settlement instruction.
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

## 3. Algorithms & Implementation Details

### 3.1 Field Validation (`Validate() error`)
`Validate` checks all invariants sequentially using early returns and returns descriptive errors via `fmt.Errorf` / `errors.New`:
1. **Transaction ID (`REQ-1`)**: If `len(r.TxID) == 0 || len(r.TxID) > 128`, return a descriptive error (e.g., `tx_id must be between 1 and 128 bytes`).
2. **Account ID (`REQ-1`)**: If `len(r.AccountID) == 0 || len(r.AccountID) > 128`, return a descriptive error (e.g., `account_id must be between 1 and 128 bytes`).
3. **Amount (`REQ-2`)**: If `r.AmountCents <= 0`, return a descriptive error (e.g., `amount_cents must be positive`).
4. **Fee Basis Points (`REQ-3`)**: If `r.FeeBps < 0 || r.FeeBps > 10_000`, return a descriptive error (e.g., `fee_bps must be between 0 and 10000`).
5. **Success (`REQ-4`)**: Return `nil` when all checks pass.

### 3.2 Exact Integer Net Calculation (`NetCents() int64`)
`NetCents` computes the net settlement amount strictly in `int64` integer arithmetic without any floating-point types or conversions (`REQ-5`):

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / basisPointsScale
	return r.AmountCents - feeCents
}
```

- Integer division truncates toward zero, matching `(AmountCents * FeeBps) / 10_000`.
- Boundary guarantees: for `FeeBps = 0`, `feeCents = 0` and `NetCents() == AmountCents`; for `FeeBps = 10_000`, `feeCents = AmountCents` and `NetCents() == 0`.

### 3.3 Strict JSON Decoding (`DecodeSettlement(raw []byte) (SettlementReceipt, error)`)
`DecodeSettlement` enforces strict boundary parsing (`REQ-6`, `REQ-7`, `REQ-8`):

1. **Decoder Setup (`REQ-6`)**:
   ```go
   dec := json.NewDecoder(bytes.NewReader(raw))
   dec.DisallowUnknownFields()
   ```
2. **Primary Object Decode**:
   ```go
   var receipt SettlementReceipt
   if err := dec.Decode(&receipt); err != nil {
       return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
   }
   ```
   This rejects empty/nil input (`io.EOF`), malformed JSON syntax, type mismatches, and any unknown JSON fields.
3. **Trailing Token Rejection (`REQ-7`)**:
   Attempt a second decode into a throwaway value (`var trailing any`):
   ```go
   var trailing any
   if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
       if err == nil {
           return SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing JSON token")
       }
       return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: invalid trailing data: %w", err)
   }
   ```
   - Whitespace after the first JSON object is ignored by `json.Decoder`, so `dec.Decode(&trailing)` returns `io.EOF` for valid single-object payloads.
   - Any second JSON value (`err == nil`) or malformed trailing bytes (`err != io.EOF`) produces a non-nil error.
4. **Post-Decode Validation (`REQ-8`)**:
   ```go
   if err := receipt.Validate(); err != nil {
       return SettlementReceipt{}, err
   }
   return receipt, nil
   ```
   All errors are explicitly checked and propagated; no error is ever discarded with `_`.

---

## 4. Error-Handling Behavior Summary

| Condition | Function | Behavior |
| :--- | :--- | :--- |
| `raw` is empty, `nil`, or malformed JSON | `DecodeSettlement` | Returns zero `SettlementReceipt{}` and wrapped `error` |
| Unknown JSON field present | `DecodeSettlement` | Returns zero `SettlementReceipt{}` and wrapped `error` from `DisallowUnknownFields()` |
| Trailing JSON token or garbage bytes after first object | `DecodeSettlement` | Returns zero `SettlementReceipt{}` and descriptive `error` |
| `TxID` or `AccountID` empty or `> 128` bytes | `Validate` / `DecodeSettlement` | Returns descriptive `error` |
| `AmountCents <= 0` | `Validate` / `DecodeSettlement` | Returns descriptive `error` |
| `FeeBps < 0` or `FeeBps > 10_000` | `Validate` / `DecodeSettlement` | Returns descriptive `error` |
| Valid payload / valid struct | `DecodeSettlement` / `Validate` | Returns populated `SettlementReceipt` and `nil` |

---

## 5. Verification Plan (`settle/receipt_test.go`)

Table-driven Go tests in `settle/receipt_test.go` will verify:
- Valid JSON decoding and `NetCents()` calculation (`10000` cents at `250` bps -> `9750` cents).
- Rejection of unknown JSON fields (`DisallowUnknownFields()`).
- Rejection of trailing JSON tokens and trailing non-JSON garbage.
- Rejection of empty and `nil` byte slices and malformed JSON.
- `Validate()` rejections for `TxID` (`""`, 129 bytes), `AccountID` (`""`, 129 bytes), `AmountCents` (`0`, `-500`), and `FeeBps` (`-1`, `10_001`).
- Boundary acceptance and `NetCents()` results for 128-byte identifiers, `AmountCents = 1`, `FeeBps = 0` (`NetCents() == 1`), and `FeeBps = 10_000` (`NetCents() == 0`).
