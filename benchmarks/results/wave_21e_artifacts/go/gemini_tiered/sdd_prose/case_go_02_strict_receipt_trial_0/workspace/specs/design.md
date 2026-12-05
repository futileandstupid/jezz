# Design Document: Go Package `settle` (`SettlementReceipt`)

## 1. Architecture & Package Layout

The `settle` package is a self-contained, zero-external-dependency Go 1.24+ package responsible for strictly decoding, validating, and computing net settlement amounts for `SettlementReceipt` records.

### File Organization

- `settle/receipt.go`: Public data model (`SettlementReceipt`), validation (`Validate`), exact integer settlement arithmetic (`NetCents`), and strict JSON decoding (`DecodeSettlement`).
- `settle/receipt_test.go`: Comprehensive table-driven unit tests using the standard `testing` package covering all requirements (REQ-1 through REQ-13) and acceptance scenarios.

### Standard Library Dependencies

- `bytes`: Wraps raw `[]byte` payloads in `bytes.NewReader` for streaming JSON decoding.
- `encoding/json`: Provides `json.NewDecoder` with `DisallowUnknownFields()`.
- `errors`: Constructs descriptive errors and inspects `io.EOF` via `errors.Is`.
- `fmt`: Wraps underlying decoding errors with contextual messages (`%w`).
- `io`: Provides `io.EOF` to verify absence of trailing tokens.

### Architectural Boundaries

- **Single Responsibility**: `SettlementReceipt` models a settlement record and encapsulates its own invariants (`Validate`) and deterministic payout calculation (`NetCents`). `DecodeSettlement` serves as the strict deserialization boundary.
- **Exact Arithmetic**: All monetary values (`AmountCents`, `FeeBps`, and intermediate products/quotients) remain strictly `int64`. No floating-point types (`float32`, `float64`) are used anywhere in the package.
- **Explicit Error Handling**: Every error is checked and returned explicitly; no errors are discarded via `_`.

---

## 2. Public Types, Constants, and Function Signatures

### Unexported Constants

```go
package settle

const (
	maxIDBytes     = 128
	maxFeeBps      = 10_000
	bpsDenominator = 10_000
)
```

### Public Type Definition

```go
package settle

type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}
```

### Public Methods & Functions

```go
func (r SettlementReceipt) Validate() error
func (r SettlementReceipt) NetCents() int64
func DecodeSettlement(raw []byte) (SettlementReceipt, error)
```

---

## 3. Detailed Algorithms

### 3.1 `Validate() error`

Validates all structural and domain invariants on `SettlementReceipt` in deterministic field order using byte length (`len(...)`) as specified by REQ-2 through REQ-6:

1. **`TxID` check (REQ-2)**: If `len(r.TxID) == 0 || len(r.TxID) > maxIDBytes`, return a descriptive error stating `tx_id` must be between 1 and 128 bytes.
2. **`AccountID` check (REQ-3)**: If `len(r.AccountID) == 0 || len(r.AccountID) > maxIDBytes`, return a descriptive error stating `account_id` must be between 1 and 128 bytes.
3. **`AmountCents` check (REQ-4)**: If `r.AmountCents <= 0`, return a descriptive error stating `amount_cents` must be positive.
4. **`FeeBps` check (REQ-5)**: If `r.FeeBps < 0 || r.FeeBps > maxFeeBps`, return a descriptive error stating `fee_bps` must be between 0 and 10000.
5. **Success (REQ-6)**: Return `nil`.

```go
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIDBytes {
		return fmt.Errorf("invalid tx_id length %d: must be between 1 and %d bytes", len(r.TxID), maxIDBytes)
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIDBytes {
		return fmt.Errorf("invalid account_id length %d: must be between 1 and %d bytes", len(r.AccountID), maxIDBytes)
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("invalid amount_cents %d: must be greater than 0", r.AmountCents)
	}
	if r.FeeBps < 0 || r.FeeBps > maxFeeBps {
		return fmt.Errorf("invalid fee_bps %d: must be between 0 and %d", r.FeeBps, maxFeeBps)
	}
	return nil
}
```

### 3.2 `NetCents() int64`

Computes the net settlement payout strictly in `int64` integer arithmetic (REQ-7):

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- Integer division truncates toward zero: for `AmountCents == 100` and `FeeBps == 333`, `(100 * 333) / 10_000 == 33_300 / 10_000 == 3`, yielding `100 - 3 == 97`.
- Boundary behavior:
  - `FeeBps == 0` -> `feeCents == 0` -> returns `r.AmountCents`.
  - `FeeBps == 10_000` -> `feeCents == r.AmountCents` -> returns `0`.
- Because `feeCents` is subtracted directly from `r.AmountCents`, total cents (`NetCents() + feeCents`) are strictly conserved without floating-point drift.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Performs strict single-document JSON decoding followed by trailing-token detection and domain validation (REQ-8 through REQ-12):

1. Initialize decoder: `dec := json.NewDecoder(bytes.NewReader(raw))`.
2. Enable strict field checking: `dec.DisallowUnknownFields()`.
3. Decode the primary JSON object into `var receipt SettlementReceipt`.
   - If `err != nil`, return `SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)`.
   - This handles empty input (`io.EOF`), truncated/malformed JSON (`*json.SyntaxError`, `io.ErrUnexpectedEOF`), type mismatches (`*json.UnmarshalTypeError`), and unknown JSON fields (REQ-9, REQ-11).
4. Verify no trailing non-whitespace tokens exist (REQ-10):
   - Call `var trailing any; err := dec.Decode(&trailing)`.
   - Because `json.Decoder` skips ASCII whitespace before scanning the next token:
     - Trailing whitespace only (e.g., spaces, tabs, newlines) returns `io.EOF` -> valid.
     - A second valid JSON value (object, array, number, string, boolean, `null`) returns `err == nil` -> return `SettlementReceipt{}, errors.New("decode settlement: unexpected trailing token")`.
     - Trailing non-JSON garbage (e.g., `trailing`) returns a non-`io.EOF` syntax error -> return `SettlementReceipt{}, fmt.Errorf("decode settlement: trailing data: %w", err)`.
5. Validate the decoded struct (REQ-12):
   - Call `if err := receipt.Validate(); err != nil { return SettlementReceipt{}, err }`.
6. Return `receipt, nil`.

```go
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		if err == nil {
			return SettlementReceipt{}, errors.New("decode settlement: unexpected trailing token")
		}
		return SettlementReceipt{}, fmt.Errorf("decode settlement: trailing data: %w", err)
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return receipt, nil
}
```

---

## 4. Error-Handling Behavior

| Failure Condition | Function | Returned Value | Error Behavior |
| --- | --- | --- | --- |
| Empty or >128-byte `TxID` | `Validate` / `DecodeSettlement` | Zero receipt (on decode) | Descriptive error referencing `tx_id` length |
| Empty or >128-byte `AccountID` | `Validate` / `DecodeSettlement` | Zero receipt (on decode) | Descriptive error referencing `account_id` length |
| `AmountCents <= 0` | `Validate` / `DecodeSettlement` | Zero receipt (on decode) | Descriptive error referencing `amount_cents` |
| `FeeBps < 0` or `FeeBps > 10_000` | `Validate` / `DecodeSettlement` | Zero receipt (on decode) | Descriptive error referencing `fee_bps` |
| Empty input `[]byte{}` or `nil` | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped `io.EOF` error |
| Malformed / truncated JSON | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped JSON syntax / unexpected EOF error |
| Unknown JSON field | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped `DisallowUnknownFields` error |
| Trailing JSON token (e.g., second object, `null`, literal) | `DecodeSettlement` | `SettlementReceipt{}` | Explicit unexpected trailing token error |
| Trailing non-JSON bytes | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped syntax error from second `Decode` call |
| JSON type mismatch (e.g., float or string for `amount_cents`) | `DecodeSettlement` | `SettlementReceipt{}` | Wrapped `*json.UnmarshalTypeError` |

### Guarantees
- **Zero-value on failure**: `DecodeSettlement` ALWAYS returns `SettlementReceipt{}` alongside any non-nil `error`, preventing callers from accidentally inspecting partially populated structs.
- **No panics**: No unchecked type assertions, nil dereferences, or divide-by-zero operations (`bpsDenominator` is constant `10_000`).
- **Error wrapping**: Standard `fmt.Errorf("...: %w", err)` preserves underlying `encoding/json` and `io` error chains for inspection via `errors.Is` / `errors.As`.

---

## 5. Verification & Test Plan (`settle/receipt_test.go`)

Unit tests in `settle/receipt_test.go` will cover:

1. **`TestSettlementReceiptValidate`**:
   - Valid nominal receipt.
   - Boundary valid cases: `len(TxID) == 1`, `len(TxID) == 128`, `len(AccountID) == 1`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`.
   - Invalid cases: `TxID == ""`, `len(TxID) == 129`, `AccountID == ""`, `len(AccountID) == 129`, `AmountCents == 0`, `AmountCents == -100`, `FeeBps == -1`, `FeeBps == 10_001`.
2. **`TestSettlementReceiptNetCents`**:
   - Standard fee: `AmountCents: 10000, FeeBps: 250` -> `9750`.
   - Zero fee: `AmountCents: 5000, FeeBps: 0` -> `5000`.
   - Full fee: `AmountCents: 1, FeeBps: 10000` -> `0`.
   - Exact integer truncation: `AmountCents: 100, FeeBps: 333` -> `97`.
   - Conservation check: `r.NetCents() + (r.AmountCents*r.FeeBps)/10_000 == r.AmountCents`.
3. **`TestDecodeSettlement`**:
   - Valid JSON payload decoding and field equality.
   - Valid JSON with trailing whitespace (`"   \n\t "`).
   - Unknown JSON field rejection -> returns zero `SettlementReceipt{}` and non-nil error.
   - Trailing second JSON object rejection -> returns zero `SettlementReceipt{}` and non-nil error.
   - Trailing JSON literal (`null`, `123`) rejection -> returns zero `SettlementReceipt{}` and non-nil error.
   - Trailing non-JSON garbage (`trailing`) rejection -> returns zero `SettlementReceipt{}` and non-nil error.
   - Empty input (`[]byte{}`) and whitespace-only input rejection.
   - Malformed / truncated JSON rejection.
   - Valid JSON failing `Validate()` (e.g., `amount_cents: 0`, missing `tx_id`, out-of-range `fee_bps`) -> returns zero `SettlementReceipt{}` and non-nil error.
