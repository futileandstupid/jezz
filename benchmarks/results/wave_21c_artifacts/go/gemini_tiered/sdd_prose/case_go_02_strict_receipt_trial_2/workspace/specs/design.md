# Design: Go `settle` Package (`SettlementReceipt`)

## 1. Module Architecture & Package Layout

The `settle` package is a self-contained, zero-external-dependency Go 1.24+ package responsible for strictly decoding, validating, and computing net integer-cent amounts for financial settlement receipts.

### File Layout

- `settle/receipt.go`: Public data model (`SettlementReceipt`), internal constants, validation method (`Validate`), exact integer-cent calculation (`NetCents`), and strict JSON decoder (`DecodeSettlement`).
- `settle/receipt_test.go`: Table-driven unit test suite using Go's `testing` package covering all functional requirements, boundary values, strict JSON decoding edge cases, and integer arithmetic invariants.

### Standard Library Dependencies

- `bytes` (`bytes.NewReader` for streaming raw byte slices into `json.Decoder`)
- `encoding/json` (`json.NewDecoder` with `DisallowUnknownFields()`)
- `errors` (descriptive error construction and `io.EOF` comparison via `errors.Is`)
- `fmt` (contextual error formatting and `%w` wrapping)
- `io` (`io.EOF` sentinel for trailing-token verification)

No third-party dependencies, reflection-based validators, or floating-point math packages are used.

---

## 2. Exact Public API & Internal Constants

### Public Type and Function Signatures

All exported identifiers, struct field names, struct tags, and signatures match `spec.md` verbatim:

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
	maxIdentifierBytes = 128
	minFeeBps          = 0
	maxFeeBps          = 10_000
	bpsDenominator     = 10_000
)
```

---

## 3. Algorithms & Behavior

### 3.1 `Validate() error`

Validates all structural and domain invariants of a `SettlementReceipt` in deterministic order and returns the first violation as a descriptive `error`, or `nil` when all checks pass.

1. **`TxID` check (REQ-1)**:
   - If `len(r.TxID) == 0` -> return error indicating `tx_id` must not be empty.
   - If `len(r.TxID) > maxIdentifierBytes` -> return error indicating `tx_id` exceeds 128 bytes (including actual length).
2. **`AccountID` check (REQ-2)**:
   - If `len(r.AccountID) == 0` -> return error indicating `account_id` must not be empty.
   - If `len(r.AccountID) > maxIdentifierBytes` -> return error indicating `account_id` exceeds 128 bytes (including actual length).
3. **`AmountCents` check (REQ-3)**:
   - If `r.AmountCents <= 0` -> return error indicating `amount_cents` must be positive.
4. **`FeeBps` check (REQ-4)**:
   - If `r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps` -> return error indicating `fee_bps` must be within `[0, 10000]`.
5. **Acceptance (REQ-5)**:
   - Return `nil`.

Note: `len(...)` measures byte length in Go strings, matching the exact `len(TxID) > 128` and `len(AccountID) > 128` specification in `spec.md`.

### 3.2 `NetCents() int64`

Computes the net settlement amount in exact `int64` cents using exclusively integer arithmetic (REQ-6):

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- **Zero floating-point usage**: No `float32`, `float64`, or `math` rounding functions are ever invoked.
- **Exact cent conservation**: Fee cents truncate toward zero via standard Go integer division (`(333 * 100) / 10_000 == 3`, yielding `NetCents() == 330`), ensuring `NetCents() + feeCents == AmountCents`.
- **Boundary behavior**:
  - `FeeBps == 0` -> `feeCents == 0`, returns `AmountCents`.
  - `FeeBps == 10_000` -> `feeCents == AmountCents`, returns `0`.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Performs strict single-object JSON decoding followed by trailing-token rejection and domain validation (REQ-7, REQ-8, REQ-9, REQ-10):

1. **Empty input guard**:
   - Passing `raw` into `bytes.NewReader(raw)` and calling `dec.Decode(&receipt)` returns `io.EOF` on empty or whitespace-only input; this is caught and returned as a descriptive error along with `SettlementReceipt{}`.
2. **Strict decoder configuration (REQ-7)**:
   - Instantiate `dec := json.NewDecoder(bytes.NewReader(raw))`.
   - Call `dec.DisallowUnknownFields()` before decoding so any unrecognized JSON key causes `dec.Decode` to fail.
3. **Primary object decode**:
   - Declare `var receipt SettlementReceipt`.
   - Call `if err := dec.Decode(&receipt); err != nil` -> return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)`.
   - Handles malformed JSON, truncated JSON, type mismatches (e.g., string for `amount_cents`, float for `int64`), and unknown fields.
   - If the JSON payload is `null`, `dec.Decode` leaves `receipt` as its zero value, which is subsequently rejected by `receipt.Validate()`.
4. **Trailing-token verification (REQ-8)**:
   - Attempt a second decode into a throwaway target: `var trailing any` and `err := dec.Decode(&trailing)`.
   - If `err == nil`: a second valid JSON token/object followed the receipt -> return `SettlementReceipt{}, errors.New("unexpected trailing JSON token after settlement receipt")`.
   - If `!errors.Is(err, io.EOF)`: invalid/non-whitespace trailing bytes followed the receipt -> return `SettlementReceipt{}, fmt.Errorf("unexpected trailing data after settlement receipt: %w", err)`.
   - If `errors.Is(err, io.EOF)`: only optional whitespace followed the JSON object; proceed.
5. **Domain validation (REQ-9)**:
   - Call `if err := receipt.Validate(); err != nil` -> return `SettlementReceipt{}, fmt.Errorf("invalid settlement receipt: %w", err)`.
6. **Success**:
   - Return `receipt, nil`.

---

## 4. Error-Handling Behavior & Invariants

| Condition | Function | Returned Receipt | Returned Error |
| :--- | :--- | :--- | :--- |
| Empty or whitespace-only `raw` | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped `io.EOF` error |
| Malformed JSON or wrong field types | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped `json` decode error |
| Unknown JSON field present | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped `json` unknown-field error |
| Trailing JSON token (e.g., `{...} {...}`, `123`) | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil descriptive trailing-token error |
| Trailing garbage (e.g., `{...} garbage`) | `DecodeSettlement` | `SettlementReceipt{}` | Non-nil wrapped trailing-data error |
| Trailing whitespace only (`" \n\t "`) | `DecodeSettlement` | Populated receipt | `nil` (if valid) |
| `TxID` empty or `> 128` bytes | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (on decode) | Non-nil descriptive `tx_id` error |
| `AccountID` empty or `> 128` bytes | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (on decode) | Non-nil descriptive `account_id` error |
| `AmountCents <= 0` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (on decode) | Non-nil descriptive `amount_cents` error |
| `FeeBps < 0` or `FeeBps > 10_000` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (on decode) | Non-nil descriptive `fee_bps` error |

### Governance Guarantees

- **No discarded errors**: Every `error` return from `dec.Decode` and `receipt.Validate` is explicitly checked and propagated; `_` is never used to discard errors.
- **Zero-value on failure**: `DecodeSettlement` always returns `SettlementReceipt{}` whenever `err != nil`, preventing callers from accidentally consuming partially decoded structs.
- **Cohesion & simplicity**: All receipt behavior lives on the `SettlementReceipt` value type and its single constructor/decoder function `DecodeSettlement`.

---

## 5. Verification & Test Plan (`settle/receipt_test.go`)

`settle/receipt_test.go` will use table-driven tests with `t.Run` subtests covering:

1. **`TestSettlementReceiptValidate`**:
   - Valid standard receipt and boundary cases (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`).
   - Invalid `TxID` (`""`, 129-byte string).
   - Invalid `AccountID` (`""`, 129-byte string).
   - Invalid `AmountCents` (`0`, `-1`, `-10000`).
   - Invalid `FeeBps` (`-1`, `10_001`).
2. **`TestSettlementReceiptNetCents`**:
   - Standard fee (`10000` cents at `250` bps -> `9750`).
   - Integer truncation (`333` cents at `100` bps -> `330`; `1` cent at `9999` bps -> `1`).
   - Boundary fees (`FeeBps == 0` -> `AmountCents`; `FeeBps == 10_000` -> `0`).
   - Large `int64` monetary values without floating-point precision loss.
3. **`TestDecodeSettlement`**:
   - Valid payload and valid payload with trailing whitespace (`" \n\t "`).
   - Unknown JSON field rejection.
   - Trailing second JSON object (`{...} {...}`), trailing number (`{...} 123`), and trailing garbage (`{...} garbage`).
   - Empty input (`[]byte("")`), whitespace-only input, `null` payload, malformed/truncated JSON, and wrong JSON field types (e.g., string or float for `amount_cents`).
   - Structurally valid JSON that violates `Validate()` invariants (verifying zero-value receipt and non-nil error).
