# Design Document: `settle` Settlement Receipt Package

## 1. Overview & Architectural Goals

The `settle` package provides a self-contained, zero-dependency Go 1.24+ domain module for ingesting, validating, and computing net monetary settlement receipts. It enforces three core invariants:

1. **Strict Ingestion**: Raw JSON payloads are decoded with `json.Decoder.DisallowUnknownFields()` and verified to contain exactly one JSON value with no trailing tokens or non-whitespace garbage.
2. **Domain Integrity**: Every decoded receipt passes `SettlementReceipt.Validate()` before being returned to callers, rejecting out-of-bounds identifiers, non-positive amounts, and out-of-range basis-point fees.
3. **Exact Integer Arithmetic**: Net settlement calculations use pure `int64` arithmetic with zero `float32` or `float64` operations, ensuring deterministic results and strict cent conservation (`net + fee == amount`).

## 2. Package & File Layout

| File | Responsibility |
| --- | --- |
| `settle/receipt.go` | Public `SettlementReceipt` struct, domain constants, `Validate()`, `NetCents()`, and `DecodeSettlement()` |
| `settle/receipt_test.go` | Table-driven unit test suite covering all normal flows, boundary conditions, validation failures, arithmetic cases, and malformed/strict JSON cases |

### Standard Library Dependencies

`settle/receipt.go` depends solely on the Go 1.24+ standard library:
- `bytes` (`bytes.NewReader`)
- `encoding/json` (`json.NewDecoder`)
- `errors` (`errors.New`, `errors.Is`)
- `fmt` (`fmt.Errorf`)
- `io` (`io.EOF`)

No third-party packages are required.

## 3. Exact Public API & Internal Constants

### Public Type & Function Signatures

All names, types, struct tags, and signatures match `spec.md` verbatim:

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

Unexported package constants avoid magic numbers and centralize domain bounds:

```go
const (
	maxIdentifierLength = 128
	minFeeBps           = int64(0)
	maxFeeBps           = int64(10_000)
	bpsDenominator      = int64(10_000)
)
```

## 4. Detailed Algorithms & Control Flow

### 4.1 `func (r SettlementReceipt) Validate() error`

Validates all domain invariants on a value receiver in deterministic field order and returns a descriptive non-nil `error` on the first violation:

1. **Transaction ID (`TxID`)**:
   - Condition: `len(r.TxID) == 0 || len(r.TxID) > maxIdentifierLength`
   - Action: return `fmt.Errorf("tx_id length must be between 1 and %d, got %d", maxIdentifierLength, len(r.TxID))`
2. **Account ID (`AccountID`)**:
   - Condition: `len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierLength`
   - Action: return `fmt.Errorf("account_id length must be between 1 and %d, got %d", maxIdentifierLength, len(r.AccountID))`
3. **Amount (`AmountCents`)**:
   - Condition: `r.AmountCents <= 0`
   - Action: return `fmt.Errorf("amount_cents must be positive, got %d", r.AmountCents)`
4. **Fee Basis Points (`FeeBps`)**:
   - Condition: `r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps`
   - Action: return `fmt.Errorf("fee_bps must be between %d and %d, got %d", minFeeBps, maxFeeBps, r.FeeBps)`
5. **Valid Receipt**:
   - Return `nil`.

> Note: Identifier length checks use `len(...)` (byte length) as specified in `REQ-2.1` and `REQ-2.2`.

### 4.2 `func (r SettlementReceipt) NetCents() int64`

Computes the net settlement amount strictly using `int64` arithmetic:

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- **Zero Floating-Point Usage**: Neither `float32` nor `float64` appears anywhere in the package.
- **Integer Truncation**: For valid receipts (`AmountCents > 0`, `0 <= FeeBps <= 10_000`), `(r.AmountCents * r.FeeBps) / 10_000` performs exact integer division truncated toward zero (e.g., `(999 * 333) / 10_000 = 332667 / 10_000 = 33`, yielding `999 - 33 = 966`).
- **Exact Cent Conservation**: `feeCents + r.NetCents() == r.AmountCents` always holds.

### 4.3 `func DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Implements a 4-stage fail-closed decoding pipeline that always returns a zero `SettlementReceipt{}` alongside any non-nil `error` and never discards errors via `_`:

1. **Initialize Strict Decoder**:
   - Create `dec := json.NewDecoder(bytes.NewReader(raw))`.
   - Enable `dec.DisallowUnknownFields()` before decoding.
2. **Decode Primary JSON Value**:
   - Declare `var receipt SettlementReceipt`.
   - Call `if err := dec.Decode(&receipt); err != nil`.
   - On error (empty input, whitespace-only input, syntax error, type mismatch, or unknown field), return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)`.
3. **Reject Trailing Tokens or Non-Whitespace Garbage**:
   - Declare `var trailing any`.
   - Call `err := dec.Decode(&trailing)`.
   - If `err == nil`: a second valid JSON token (e.g., `{...}{...}`, `{...} 123`, `{...} null`) exists after the primary object; return `SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing JSON data")`.
   - If `!errors.Is(err, io.EOF)`: non-whitespace trailing garbage (e.g., `{...} invalid`) exists; return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: trailing data: %w", err)`.
   - If `errors.Is(err, io.EOF)`: only optional trailing whitespace remained; continue.
4. **Run Domain Validation**:
   - Call `if err := receipt.Validate(); err != nil`.
   - On error (including JSON `null`, which decodes into a zero struct and fails validation), return `SettlementReceipt{}, fmt.Errorf("validate settlement receipt: %w", err)`.
5. **Return Validated Receipt**:
   - Return `receipt, nil`.

## 5. Error-Handling Behavior Matrix

| Input / Condition | Function | Returned `SettlementReceipt` | Returned `error` |
| --- | --- | --- | --- |
| Empty `[]byte{}` or whitespace-only | `DecodeSettlement` | Zero value | Non-nil (wraps `io.EOF`) |
| Malformed JSON (`{"tx_id":`) | `DecodeSettlement` | Zero value | Non-nil (wraps JSON syntax error) |
| Unknown JSON field (`"extra":"unexpected"`) | `DecodeSettlement` | Zero value | Non-nil (wraps `DisallowUnknownFields` error) |
| Field type mismatch (e.g., string for `amount_cents`) | `DecodeSettlement` | Zero value | Non-nil (wraps `*json.UnmarshalTypeError`) |
| Trailing JSON value (`{...}{...}`, `{...} 123`) | `DecodeSettlement` | Zero value | Non-nil (`unexpected trailing JSON data`) |
| Trailing non-JSON bytes (`{...} invalid`) | `DecodeSettlement` | Zero value | Non-nil (wraps trailing syntax error) |
| Trailing whitespace (`{...}  \n\t `) | `DecodeSettlement` | Populated struct | `nil` |
| JSON literal `null` | `DecodeSettlement` | Zero value | Non-nil (fails `Validate()`) |
| `TxID` empty or `> 128` bytes | `Validate` / `DecodeSettlement` | Zero value (decode) | Non-nil descriptive error |
| `AccountID` empty or `> 128` bytes | `Validate` / `DecodeSettlement` | Zero value (decode) | Non-nil descriptive error |
| `AmountCents <= 0` | `Validate` / `DecodeSettlement` | Zero value (decode) | Non-nil descriptive error |
| `FeeBps < 0` or `FeeBps > 10_000` | `Validate` / `DecodeSettlement` | Zero value (decode) | Non-nil descriptive error |

### Error-Handling Invariants
- No errors are discarded via `_` anywhere in `settle/receipt.go`.
- Underlying `encoding/json` and validation errors are wrapped with `%w` so callers can inspect root causes with `errors.Is` / `errors.As`.
- `DecodeSettlement` never returns a partially populated `SettlementReceipt` when returning a non-nil `error`.

## 6. Verification & Test Plan (`settle/receipt_test.go`)

The test suite in `settle/receipt_test.go` uses standard Go `testing` with table-driven subtests (`t.Run`):

1. **`TestSettlementReceiptValidate`**:
   - Valid nominal receipt.
   - Valid boundary receipts: 1-byte and 128-byte `TxID` and `AccountID`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`.
   - Invalid `TxID`: empty string `""`, 129-byte string.
   - Invalid `AccountID`: empty string `""`, 129-byte string.
   - Invalid `AmountCents`: `0`, `-1`, `-100`.
   - Invalid `FeeBps`: `-1`, `10_001`.
2. **`TestSettlementReceiptNetCents`**:
   - Nominal case: `AmountCents=10000`, `FeeBps=250` -> `9750`.
   - Integer truncation case: `AmountCents=999`, `FeeBps=333` -> `966` (`(999 * 333) / 10_000 == 33`).
   - Zero fee boundary: `AmountCents=5000`, `FeeBps=0` -> `5000`.
   - Full fee boundary: `AmountCents=5000`, `FeeBps=10_000` -> `0`.
   - Sub-cent fee truncation: `AmountCents=1`, `FeeBps=9_999` -> `1` (`(1 * 9999) / 10_000 == 0`).
3. **`TestDecodeSettlement`**:
   - Valid JSON payload verifying all struct fields, `Validate() == nil`, and `NetCents()`.
   - Valid JSON with leading and trailing whitespace (`  \n\t `).
   - Unknown JSON field rejection (verifies zero struct returned).
   - Trailing JSON object (`{...}{...}`), trailing JSON number (`{...} 123`), trailing garbage (`{...} invalid`).
   - Empty input (`[]byte{}`), `nil` slice, whitespace-only input, malformed JSON (`{"tx_id":`), JSON `null`.
   - Syntactically valid JSON failing domain validation (empty `tx_id`, empty `account_id`, non-positive `amount_cents`, out-of-range `fee_bps`), asserting zero `SettlementReceipt` on every error.

## 7. Requirement Traceability

| Requirement | Design Component |
| --- | --- |
| `REQ-1.1` | `SettlementReceipt` struct and JSON tags in `settle/receipt.go` |
| `REQ-2.1` – `REQ-2.5` | `SettlementReceipt.Validate()` and domain constants in `settle/receipt.go` |
| `REQ-3.1` | `SettlementReceipt.NetCents()` using pure `int64` arithmetic in `settle/receipt.go` |
| `REQ-4.1` – `REQ-4.7` | `DecodeSettlement(raw []byte)` strict decoder, trailing EOF check, validation call, and explicit error handling in `settle/receipt.go` |
| `REQ-5.1` | Table-driven unit test suite in `settle/receipt_test.go` |
