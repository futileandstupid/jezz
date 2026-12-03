# design.md
# Design: Settlement Receipt (`settle`)

## 1. Architecture & Module Layout

The `settle` package is a self-contained Go 1.24+ domain and serialization module with zero external dependencies beyond the Go standard library (`bytes`, `encoding/json`, `errors`, `fmt`, `io`).

### File Structure

- `settle/receipt.go`: Defines the `SettlementReceipt` model, domain validation (`Validate`), exact integer net-amount calculation (`NetCents`), and strict JSON boundary decoding (`DecodeSettlement`).
- `settle/receipt_test.go`: Comprehensive `testing`-based unit test suite covering normal flows, boundary conditions, validation failures, and strict JSON decoding edge cases.

### Design Principles

1. **Separation of Concerns**: Structural JSON deserialization (`DecodeSettlement`) is decoupled from domain invariant enforcement (`Validate`), allowing callers to inspect or log decoded payloads before or alongside validation.
2. **Exact Integer Arithmetic**: All monetary calculations operate strictly on `int64` values with integer division, avoiding `float32`/`float64` conversions.
3. **Strict Input Containment**: Unknown JSON fields, empty payloads, malformed syntax, and trailing tokens are explicitly rejected at the decoding boundary.

---

## 2. Public Types & Function Signatures

All exported identifiers in `package settle` match `spec.md` verbatim:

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

```go
const (
	maxIDLength = 128
	maxFeeBps   = 10_000
)
```

---

## 3. Algorithms & Behavior

### 3.1 `Validate() error` (REQ-1)

`Validate` checks all domain invariants sequentially and returns a descriptive non-nil `error` on the first violation, or `nil` if all checks pass:

1. **Transaction ID (`TxID`)**: Must satisfy `len(r.TxID) > 0 && len(r.TxID) <= maxIDLength` (`128`).
   - If empty: returns `errors.New("tx_id must not be empty")`.
   - If `> 128`: returns `fmt.Errorf("tx_id length %d exceeds maximum %d", len(r.TxID), maxIDLength)`.
2. **Account ID (`AccountID`)**: Must satisfy `len(r.AccountID) > 0 && len(r.AccountID) <= maxIDLength` (`128`).
   - If empty: returns `errors.New("account_id must not be empty")`.
   - If `> 128`: returns `fmt.Errorf("account_id length %d exceeds maximum %d", len(r.AccountID), maxIDLength)`.
3. **Gross Amount (`AmountCents`)**: Must satisfy `r.AmountCents > 0`.
   - Otherwise: returns `fmt.Errorf("amount_cents must be positive, got %d", r.AmountCents)`.
4. **Fee Basis Points (`FeeBps`)**: Must satisfy `r.FeeBps >= 0 && r.FeeBps <= maxFeeBps` (`10_000`).
   - Otherwise: returns `fmt.Errorf("fee_bps must be between 0 and %d, got %d", maxFeeBps, r.FeeBps)`.

### 3.2 `NetCents() int64` (REQ-2)

`NetCents` computes the net settlement amount in integer cents using exact `int64` arithmetic:

```go
func (r SettlementReceipt) NetCents() int64 {
	fee := (r.AmountCents * r.FeeBps) / maxFeeBps
	return r.AmountCents - fee
}
```

- **Precision**: No floating-point types are used. Integer division `(AmountCents * FeeBps) / 10_000` truncates fractional cents toward zero.
- **Boundary Behavior**:
  - When `FeeBps == 0`, `fee == 0` and `NetCents()` returns `AmountCents`.
  - When `FeeBps == 10_000`, `fee == AmountCents` and `NetCents()` returns `0`.
  - Example: `AmountCents = 1005`, `FeeBps = 250` -> `fee = 251250 / 10000 = 25` -> `NetCents() = 1005 - 25 = 980`.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)` (REQ-3, REQ-4, REQ-5)

`DecodeSettlement` performs strict single-object JSON decoding:

1. Create a `bytes.NewReader(raw)` and initialize `dec := json.NewDecoder(bytes.NewReader(raw))`.
2. Enable strict field checking via `dec.DisallowUnknownFields()`.
3. Decode into `var receipt SettlementReceipt`:
   - `if err := dec.Decode(&receipt); err != nil { return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err) }`
   - This rejects empty input (`io.EOF`), malformed JSON, wrong JSON types, and unknown JSON fields.
4. Verify no trailing JSON tokens or non-whitespace trailing data exist:
   - Attempt a second decode into `var trailing any` (or read `dec.Token()`):
   - `err := dec.Decode(&trailing)`
   - If `err == nil`: a second JSON value was present; return `SettlementReceipt{}, errors.New("decode settlement: unexpected trailing JSON token")`.
   - If `!errors.Is(err, io.EOF)`: malformed trailing bytes were present; return `SettlementReceipt{}, fmt.Errorf("decode settlement: trailing data: %w", err)`.
5. Return `receipt, nil`.

---

## 4. Error Handling & Edge Cases

- **No Ignored Errors**: Every error from `dec.Decode` is inspected and either wrapped with `%w` or converted into a contextual error; no errors are discarded via `_`.
- **Whitespace Handling**: Standard JSON whitespace before/after the single JSON object is permitted by `json.NewDecoder`, while any trailing token or non-whitespace byte causes `dec.Decode(&trailing)` to return `nil` or a syntax error instead of `io.EOF`, triggering rejection.
- **Null / Empty Input**: `nil` or `[]byte{}` or whitespace-only `[]byte("   ")` causes the first `dec.Decode(&receipt)` to return `io.EOF`, which `DecodeSettlement` wraps and returns as an error.

---

## 5. Verification Strategy (`settle/receipt_test.go`, REQ-6)

Unit tests in `settle/receipt_test.go` will use table-driven subtests (`t.Run`) without discarding any returned errors:

1. **Validation (`TestSettlementReceipt_Validate`)**:
   - Valid receipt (`tx-123`, `acct-456`, `10000`, `250`) -> `nil`.
   - Boundary valid lengths (`len == 1` and `len == 128`) for `TxID` and `AccountID` -> `nil`.
   - Invalid `TxID`: empty (`""`) and length `129` -> non-nil error.
   - Invalid `AccountID`: empty (`""`) and length `129` -> non-nil error.
   - Invalid `AmountCents`: `0` and `-1` -> non-nil error.
   - Invalid `FeeBps`: `-1` and `10_001` -> non-nil error.
   - Boundary valid `FeeBps`: `0` and `10_000` -> `nil`.
2. **Net Calculation (`TestSettlementReceipt_NetCents`)**:
   - `AmountCents: 1005, FeeBps: 250` -> `980`.
   - `AmountCents: 5000, FeeBps: 0` -> `5000`.
   - `AmountCents: 5000, FeeBps: 10_000` -> `0`.
3. **Strict Decoding (`TestDecodeSettlement`)**:
   - Valid JSON object (with and without surrounding whitespace) -> expected `SettlementReceipt`, `nil` error.
   - Unknown field (`"extra":"bad"`) -> non-nil error.
   - Empty input (`nil`, `[]byte{}`, `[]byte("   ")`) -> non-nil error.
   - Malformed JSON (`{"tx_id":`) -> non-nil error.
   - Trailing JSON object (`{...} {"extra":1}`) -> non-nil error.
   - Trailing non-JSON text (`{...} garbage`) -> non-nil error.
