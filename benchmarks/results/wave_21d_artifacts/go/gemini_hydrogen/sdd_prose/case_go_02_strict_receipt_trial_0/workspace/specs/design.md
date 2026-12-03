# Design: Settlement Receipt (`settle`)

## 1. Overview & Architecture

The `settle` package targets **Go 1.24+** and provides strict JSON ingestion, domain validation, and exact integer net-settlement calculation using only the Go standard library (`bytes`, `encoding/json`, `errors`, `fmt`, `io`).

### Package Layout
- **Package**: `settle`
- **Implementation**: `settle/receipt.go`
- **Unit Tests**: `settle/receipt_test.go`

### Design Principles
- **Zero Floating-Point Arithmetic**: All monetary values (`AmountCents`) and basis-point fees (`FeeBps`) use `int64` exclusively so cent calculations are exact and deterministic.
- **Fail-Closed Decoding**: `json.NewDecoder` is configured with `DisallowUnknownFields()` and followed by a second `Decode` check to reject trailing tokens or non-whitespace garbage.
- **Explicit Error Handling**: Every validation and decoding failure returns a descriptive `error` without discarding errors.

---

## 2. Public API & Constants

### Exported Type & Functions
```go
package settle

const (
	maxIdentifierBytes = 128
	bpsDenominator     = int64(10_000)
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

### Unexported Constants
- `maxIdentifierBytes = 128`: Maximum permitted byte length for `TxID` and `AccountID` (REQ-5).
- `bpsDenominator = int64(10_000)`: Basis-point divisor (`10,000` bps = 100%) used for both `FeeBps` upper-bound validation (REQ-7) and `NetCents` fee computation (REQ-8).

---

## 3. Algorithms & Behavior

### 3.1 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`
1. **Empty / Reader Setup**: Wrap `raw` in `bytes.NewReader(raw)` and construct `dec := json.NewDecoder(bytes.NewReader(raw))`.
2. **Strict Field Checking (REQ-1)**: Call `dec.DisallowUnknownFields()` before decoding.
3. **Primary Decode (REQ-1, REQ-3)**: Decode into `var r SettlementReceipt` via `if err := dec.Decode(&r); err != nil`. This rejects:
   - Empty input (`io.EOF`),
   - Malformed JSON syntax,
   - Type mismatches (e.g., string for `amount_cents`),
   - Any unknown JSON object keys.
4. **Trailing Token Rejection (REQ-2)**: Perform a second decode into `var trailing any`:
   - Call `err := dec.Decode(&trailing)`.
   - If `err == nil`, a second JSON value was present; return a descriptive error.
   - If `!errors.Is(err, io.EOF)`, malformed trailing data was present; return a wrapped error.
   - Trailing whitespace alone causes `dec.Decode(&trailing)` to return `io.EOF`, which is accepted.
5. **Domain Validation (REQ-4)**: Invoke `if err := r.Validate(); err != nil` and return `SettlementReceipt{}, err` on failure.
6. **Return**: Return `r, nil`.

### 3.2 `(r SettlementReceipt) Validate() error`
Checks are evaluated sequentially with early returns:
1. **Transaction ID (REQ-5)**: If `len(r.TxID) == 0 || len(r.TxID) > maxIdentifierBytes`, return an error indicating `tx_id` must be 1..128 bytes.
2. **Account ID (REQ-5)**: If `len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierBytes`, return an error indicating `account_id` must be 1..128 bytes.
3. **Amount (REQ-6)**: If `r.AmountCents <= 0`, return an error indicating `amount_cents` must be positive.
4. **Fee Basis Points (REQ-7)**: If `r.FeeBps < 0 || r.FeeBps > bpsDenominator`, return an error indicating `fee_bps` must be within `0..10000`.
5. **Return**: `nil` when all checks pass.

### 3.3 `(r SettlementReceipt) NetCents() int64`
Computes net settlement cents using pure `int64` arithmetic (REQ-8):
```go
feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
return r.AmountCents - feeCents
```
Integer division truncates the fee toward zero before subtracting from `AmountCents`, ensuring exact integer conservation (`NetCents() + feeCents == AmountCents`) with zero floating-point drift.

---

## 4. Error Handling

| Condition | Function | Behavior |
|---|---|---|
| Empty input / `io.EOF` | `DecodeSettlement` | Returns wrapped decode error (`SettlementReceipt{}, err`) |
| Malformed JSON or type mismatch | `DecodeSettlement` | Returns wrapped `json` decode error |
| Unknown JSON field | `DecodeSettlement` | Rejected by `DisallowUnknownFields()`, returns wrapped error |
| Trailing JSON token or garbage | `DecodeSettlement` | Detected by second `Decode` not returning `io.EOF`, returns error |
| Invalid `TxID` / `AccountID` (`len == 0` or `len > 128`) | `Validate` / `DecodeSettlement` | Returns descriptive validation error |
| `AmountCents <= 0` | `Validate` / `DecodeSettlement` | Returns descriptive validation error |
| `FeeBps < 0` or `FeeBps > 10_000` | `Validate` / `DecodeSettlement` | Returns descriptive validation error |

---

## 5. Verification Plan (`settle/receipt_test.go`)

Unit tests in `settle/receipt_test.go` will use standard `testing` table-driven tests covering:
1. **Happy Path & Net Calculation**: Valid JSON decoding and `NetCents()` verification (`10000` cents at `250` bps -> `9750`).
2. **Trailing Whitespace**: Valid JSON followed by spaces and newlines succeeds.
3. **Decode Rejections**: Empty input, malformed JSON, wrong JSON field types, unknown JSON fields (`"extra":true`), trailing JSON object (`{"extra":1}`), and trailing non-JSON garbage.
4. **Identifier Boundaries**: `TxID` and `AccountID` lengths `0` (error), `1` (ok), `128` (ok), `129` (error).
5. **Amount Boundaries**: `AmountCents` values `-100` (error), `0` (error), `1` (ok).
6. **Fee Basis Points Boundaries**: `FeeBps` values `-1` (error), `0` (ok), `10000` (ok), `10001` (error).
7. **Exact Integer Truncation**: `AmountCents == 1001`, `FeeBps == 333` -> `NetCents() == 968`; `FeeBps == 0` -> `AmountCents`; `FeeBps == 10000` -> `0`.
