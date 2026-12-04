# Design Document: `settle` Package — Settlement Receipt Decoding, Validation, and Net Calculation

## 1. Architecture & Module Layout

The `settle` package is a self-contained, zero-external-dependency Go 1.24+ package responsible for decoding, validating, and computing exact integer net settlement amounts for settlement receipts.

### File Layout
- `settle/receipt.go` — Public `SettlementReceipt` type, domain validation (`Validate`), exact integer net-cent calculation (`NetCents`), and strict JSON decoding (`DecodeSettlement`).
- `settle/receipt_test.go` — Table-driven Go unit tests covering normal flows, boundary conditions, validation failures, unknown JSON fields, trailing tokens/garbage, and integer arithmetic conservation.

### Standard Library Dependencies
- `settle/receipt.go`: `bytes`, `encoding/json`, `errors`, `fmt`, `io`
- `settle/receipt_test.go`: `strings`, `testing`

### Constitutional Alignment
- **Go 1.24+ & Explicit Errors**: Every error is inspected and propagated; no error is discarded via `_`.
- **Strict JSON Containment**: Uses `json.NewDecoder` with `DisallowUnknownFields()` and explicit EOF verification to reject unknown fields, malformed payloads, and trailing tokens.
- **Exact Integer Arithmetic**: All monetary calculations use `int64` exclusively with no floating-point types or conversions.
- **Single Responsibility**: `SettlementReceipt` encapsulates settlement receipt data, its own domain invariants (`Validate`), and its deterministic net calculation (`NetCents`), while `DecodeSettlement` serves as the strict deserialization boundary.

---

## 2. Public API & Constants

### Exact Package, Type, and Function Definitions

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

### Unexported Domain Constants

```go
const (
	maxIDLength    = 128
	minFeeBps      = int64(0)
	maxFeeBps      = int64(10_000)
	bpsDenominator = int64(10_000)
)
```

---

## 3. Component Design & Algorithms

### 3.1 `Validate() error`

Validates all domain invariants on a `SettlementReceipt` in deterministic order and returns a descriptive error on the first violation, or `nil` if all checks pass:

1. **`TxID` length check**: If `len(r.TxID) == 0 || len(r.TxID) > maxIDLength`, return a descriptive error stating `tx_id` must be between 1 and 128 bytes.
2. **`AccountID` length check**: If `len(r.AccountID) == 0 || len(r.AccountID) > maxIDLength`, return a descriptive error stating `account_id` must be between 1 and 128 bytes.
3. **`AmountCents` positivity check**: If `r.AmountCents <= 0`, return a descriptive error stating `amount_cents` must be greater than 0.
4. **`FeeBps` range check**: If `r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps`, return a descriptive error stating `fee_bps` must be between 0 and 10000.
5. Return `nil`.

*Design note*: Using `len(r.TxID)` and `len(r.AccountID)` enforces exact byte-length bounds (`1 <= len <= 128`) as specified in REQ-2.

### 3.2 `NetCents() int64`

Computes the net settlement amount in integer cents without floating-point arithmetic:

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- **Determinism & Cent Conservation**: For any validated receipt (`AmountCents > 0`, `0 <= FeeBps <= 10_000`), Go's integer division truncates toward zero, producing an exact integer `feeCents` in `[0, AmountCents]`. The identity `feeCents + NetCents() == AmountCents` always holds.
- **Boundary Behavior**:
  - `FeeBps == 0` yields `feeCents == 0`, returning `r.AmountCents`.
  - `FeeBps == 10_000` yields `feeCents == r.AmountCents`, returning `0`.
  - Example (`AmountCents == 1001`, `FeeBps == 333`): `(1001 * 333) / 10000 = 333333 / 10000 = 33`, returning `1001 - 33 = 968`.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Decodes raw JSON bytes into a validated `SettlementReceipt` using a strict four-stage pipeline:

```go
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); err == nil {
		return SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing JSON token")
	} else if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: trailing data: %w", err)
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return receipt, nil
}
```

**Pipeline Steps**:
1. **Decoder Initialization**: Wrap `raw` in `bytes.NewReader(raw)`, construct `json.NewDecoder`, and call `dec.DisallowUnknownFields()`.
2. **Primary Object Decode**: Decode the first JSON value into `receipt`. Any empty payload (`io.EOF`), malformed JSON syntax, wrong JSON type, or unknown field produces a non-nil wrapped error and returns `SettlementReceipt{}`.
3. **Trailing Token / Garbage Rejection**: Attempt a second `dec.Decode(&trailing)`:
   - If `err == nil`, a second JSON value (object, array, primitive, etc.) followed the first object -> return `SettlementReceipt{}` and a descriptive error.
   - If `err != nil && !errors.Is(err, io.EOF)`, non-JSON trailing bytes or syntax garbage followed the first object -> return `SettlementReceipt{}` and a wrapped error.
   - If `errors.Is(err, io.EOF)`, only optional whitespace remained after the first JSON value -> proceed.
4. **Domain Validation**: Invoke `receipt.Validate()`. If validation fails, return `SettlementReceipt{}` and the validation error.
5. **Success**: Return `receipt, nil`.

---

## 4. Error-Handling Behavior

| Condition | Trigger | Return Value |
| --- | --- | --- |
| Empty / whitespace-only input | `DecodeSettlement([]byte(""))` | `SettlementReceipt{}`, wrapped `io.EOF` error |
| Malformed JSON | `DecodeSettlement([]byte("{"))` | `SettlementReceipt{}`, wrapped `*json.SyntaxError` |
| Unknown JSON field | `{"tx_id":..., "extra":true}` | `SettlementReceipt{}`, wrapped `json` unknown-field error |
| Wrong JSON field type | `{"amount_cents":"100"}` | `SettlementReceipt{}`, wrapped `*json.UnmarshalTypeError` |
| Trailing JSON token | `{...} {"tx_id":"tx-2"}` | `SettlementReceipt{}`, descriptive trailing-token error |
| Trailing non-JSON garbage | `{...} trailing` | `SettlementReceipt{}`, wrapped trailing-data syntax error |
| Empty or >128-byte `TxID` | `Validate()` / `DecodeSettlement()` | `SettlementReceipt{}` (for decode), descriptive `tx_id` error |
| Empty or >128-byte `AccountID` | `Validate()` / `DecodeSettlement()` | `SettlementReceipt{}` (for decode), descriptive `account_id` error |
| `AmountCents <= 0` | `Validate()` / `DecodeSettlement()` | `SettlementReceipt{}` (for decode), descriptive `amount_cents` error |
| `FeeBps < 0` or `FeeBps > 10_000` | `Validate()` / `DecodeSettlement()` | `SettlementReceipt{}` (for decode), descriptive `fee_bps` error |

All errors from `encoding/json` are wrapped with `fmt.Errorf("...: %w", err)` so callers can inspect underlying errors via `errors.Is` / `errors.As`. On any failure in `DecodeSettlement`, a zero-value `SettlementReceipt{}` is always returned.

---

## 5. Verification & Test Plan (`settle/receipt_test.go`)

Unit tests are organized as table-driven `testing.T` functions runnable via `go test -v ./...`:

1. **`TestDecodeSettlement_Valid`**:
   - Standard payload (`tx-1001`, `acct-42`, `10000`, `250`) -> verifies struct fields and `NetCents() == 9750`.
   - Payload with leading/trailing whitespace and newlines.
   - Boundary valid values (`len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0` and `FeeBps == 10000`).
2. **`TestDecodeSettlement_Errors`**:
   - Unknown field (`"extra": true`).
   - Trailing JSON object (`{...} {"tx_id":"tx-1002"}`).
   - Trailing JSON primitive (`{...} 123`).
   - Trailing non-JSON garbage (`{...} trailing`).
   - Empty input (`""`) and whitespace-only input (`"   "`).
   - Malformed JSON (`"{"`, truncated object).
   - Domain validation failure propagated through `DecodeSettlement` (e.g., `amount_cents: 0`, `fee_bps: 10001`, missing `tx_id`).
   - Verifies both `err != nil` and returned receipt equals zero-value `SettlementReceipt{}`.
3. **`TestSettlementReceipt_Validate`**:
   - Empty `TxID`, 129-byte `TxID`, empty `AccountID`, 129-byte `AccountID`.
   - `AmountCents == 0`, `AmountCents == -500`.
   - `FeeBps == -1`, `FeeBps == 10001`.
   - Valid boundary cases (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10000`).
4. **`TestSettlementReceipt_NetCents`**:
   - Standard fee: `AmountCents: 10000, FeeBps: 250` -> `9750`.
   - Integer truncation: `AmountCents: 1001, FeeBps: 333` -> `968`.
   - Zero fee: `AmountCents: 12345, FeeBps: 0` -> `12345`.
   - Full fee: `AmountCents: 12345, FeeBps: 10000` -> `0`.
   - Sub-cent fee truncation: `AmountCents: 1, FeeBps: 9999` -> `1`.
