# Design: Settlement Receipt (`settle`)

## 1. Architecture & Module Layout

The `settle` package is a self-contained Go 1.24+ domain package relying exclusively on the Go standard library (`bytes`, `encoding/json`, `errors`, `fmt`, `io`). It isolates settlement receipt modeling, invariant validation, exact integer fee arithmetic, and hardened JSON deserialization into a single cohesive file with a companion unit test suite.

### File Layout

- `settle/receipt.go` — Public `SettlementReceipt` model, internal validation constants, `Validate()` method, `NetCents()` method, and `DecodeSettlement(raw []byte)` function.
- `settle/receipt_test.go` — Table-driven unit tests verifying validation boundaries, exact integer arithmetic, strict JSON decoding, trailing-token rejection, and malformed input handling.

### Data Flow

```text
raw []byte
   │
   ▼
bytes.NewReader(raw) ──► json.NewDecoder (DisallowUnknownFields)
   │
   ├─► Decode(&receipt) ──► syntax / type / unknown-field error? ──► return zero, err
   │
   ├─► Decode(&trailing) ─► err != io.EOF? (extra token/garbage) ──► return zero, err
   │
   ├─► receipt.Validate() ─► invariant violation? ─────────────────► return zero, err
   │
   ▼
return receipt, nil
```

## 2. Exact Public API Definitions

All package paths, type names, struct fields, JSON tags, and signatures match `spec.md` verbatim:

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
	maxIdentifierLength = 128
	maxFeeBps           = int64(10_000)
)
```

## 3. Component Design & Algorithms

### 3.1 Validation: `(r SettlementReceipt) Validate() error`

Validates all structural and domain invariants sequentially using value semantics (no mutation):

1. **Transaction ID (`REQ-VAL-01`)**: Check `len(r.TxID) == 0 || len(r.TxID) > maxIdentifierLength`. If true, return a descriptive error (e.g., `fmt.Errorf("invalid tx_id length %d: must be between 1 and %d", len(r.TxID), maxIdentifierLength)`).
2. **Account ID (`REQ-VAL-02`)**: Check `len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierLength`. If true, return a descriptive error (e.g., `fmt.Errorf("invalid account_id length %d: must be between 1 and %d", len(r.AccountID), maxIdentifierLength)`).
3. **Amount (`REQ-VAL-03`)**: Check `r.AmountCents <= 0`. If true, return a descriptive error (e.g., `fmt.Errorf("invalid amount_cents %d: must be positive", r.AmountCents)`).
4. **Fee Rate (`REQ-VAL-04`)**: Check `r.FeeBps < 0 || r.FeeBps > maxFeeBps`. If true, return a descriptive error (e.g., `fmt.Errorf("invalid fee_bps %d: must be between 0 and %d", r.FeeBps, maxFeeBps)`).
5. **Success (`REQ-VAL-05`)**: Return `nil`.

**Complexity**: $O(1)$ time, $O(1)$ space.

### 3.2 Net Settlement Calculation: `(r SettlementReceipt) NetCents() int64`

Computes the net settlement amount strictly in `int64` integer arithmetic with zero floating-point operations (`REQ-NET-01` through `REQ-NET-03`):

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / maxFeeBps
	return r.AmountCents - feeCents
}
```

- **Exactness & Conservation**: `feeCents + r.NetCents() == r.AmountCents` holds identically for all valid receipts, eliminating floating-point drift.
- **Truncation Semantics**: Go integer division `/` truncates toward zero. For example, with `AmountCents = 101` and `FeeBps = 333`, `(101 * 333) / 10_000 = 33633 / 10_000 = 3`, yielding `101 - 3 = 98`.
- **Boundary Behavior**:
  - `FeeBps == 0`: `feeCents == 0`, returns `r.AmountCents`.
  - `FeeBps == 10_000`: `feeCents == r.AmountCents`, returns `0`.
- **Complexity**: $O(1)$ time, $O(1)$ space.

### 3.3 Strict JSON Decoding: `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Decodes a single JSON object from `raw` with strict schema enforcement, trailing-token rejection, and post-decode domain validation (`REQ-DEC-01` through `REQ-DEC-06`):

1. **Decoder Initialization**:
   - Create `dec := json.NewDecoder(bytes.NewReader(raw))`.
   - Call `dec.DisallowUnknownFields()` so any JSON key not matching `tx_id`, `account_id`, `amount_cents`, or `fee_bps` causes `Decode` to fail.
2. **Primary Decode**:
   - Declare `var receipt SettlementReceipt`.
   - Call `if err := dec.Decode(&receipt); err != nil` and return `SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)`.
   - This rejects empty input (`io.EOF`), malformed JSON syntax, type mismatches (e.g., string for `amount_cents`), and unknown fields.
3. **Trailing Token Rejection**:
   - Declare `var trailing any`.
   - Call `err := dec.Decode(&trailing)`.
   - If `!errors.Is(err, io.EOF)`, return `SettlementReceipt{}, fmt.Errorf("decode settlement: unexpected trailing data")` (wrapping `err` when `err != nil` for malformed trailing bytes, or returning an explicit error when `err == nil` indicating a second JSON value was present).
   - Leading and trailing JSON whitespace (`' '`, `'\t'`, `'\r'`, `'\n'`) is skipped by `json.Decoder`, so valid payloads with surrounding whitespace yield `io.EOF` and succeed.
4. **Domain Validation**:
   - Call `if err := receipt.Validate(); err != nil` and return `SettlementReceipt{}, err`.
   - This also catches edge cases such as a bare JSON `null` literal, which decodes into a zero-value `SettlementReceipt` and is subsequently rejected by `Validate()`.
5. **Return**:
   - Return `receipt, nil`.

## 4. Error-Handling Behavior

- **No Discarded Errors (`REQ-ENG-01`)**: Every error returned by `dec.Decode` and `receipt.Validate` is explicitly checked and propagated. No errors are discarded via `_`.
- **Zero-Value Return on Failure**: Whenever `DecodeSettlement` returns a non-nil `error`, it strictly returns `SettlementReceipt{}` (the zero value) alongside the error so callers cannot accidentally consume partially decoded data.
- **Error Wrapping**: Underlying `encoding/json` decode errors are wrapped with `%w` so callers can inspect syntax or type errors if needed, while validation errors provide clear, field-specific diagnostic messages.

## 5. Verification & Test Plan (`settle/receipt_test.go`)

Unit tests in `settle/receipt_test.go` (using standard `testing` package) will use table-driven subtests (`t.Run`) covering:

1. **`TestSettlementReceiptValidate`**:
   - Valid standard receipt (`tx_001`, `acct_123`, `10000`, `250`).
   - Boundary valid receipts: `len(TxID) == 1` and `128`, `len(AccountID) == 1` and `128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`.
   - Invalid `TxID`: empty string `""`, 129-byte string.
   - Invalid `AccountID`: empty string `""`, 129-byte string.
   - Invalid `AmountCents`: `0`, `-500`.
   - Invalid `FeeBps`: `-1`, `10_001`.
2. **`TestSettlementReceiptNetCents`**:
   - Standard fee: `AmountCents: 10000, FeeBps: 250` -> `9750`.
   - Truncation toward zero: `AmountCents: 101, FeeBps: 333` -> `98`.
   - Zero fee: `FeeBps: 0` -> `AmountCents` unchanged.
   - Full fee: `FeeBps: 10_000` -> `0`.
   - Small amount where fee truncates to 0: `AmountCents: 1, FeeBps: 9999` -> `1`.
3. **`TestDecodeSettlement`**:
   - Valid payload with surrounding/trailing whitespace (`"   \n"`) -> returns expected struct and `nil` error.
   - Unknown JSON field (`"extra": true`) -> zero struct and non-nil error.
   - Trailing second JSON object (`{...} {"tx_id":"tx_2"}`) -> zero struct and non-nil error.
   - Trailing scalar/literal or garbage bytes (`{...} 123`, `{...} garbage`) -> zero struct and non-nil error.
   - Malformed JSON (`{"tx_id":"tx_1"`) and empty input (`[]byte{}`) -> zero struct and non-nil error.
   - JSON `null` -> zero struct and non-nil validation error.
   - Valid JSON failing `Validate()` (e.g., `amount_cents: 0`, `fee_bps: 10001`, empty `tx_id`) -> zero struct and non-nil validation error.
