# Design Document: Settlement Receipt Package (`settle`)

## 1. Architecture & File Layout

Target runtime: **Go 1.24+**

- `settle/receipt.go`: Core domain model, validation, exact integer net-settlement calculation, and strict JSON decoder.
- `settle/receipt_test.go`: Unit test suite covering all EARS requirements (`REQ-1` through `REQ-8`), boundary conditions, error paths, and JSON decoding edge cases.

The package has no external dependencies outside the Go standard library (`bytes`, `encoding/json`, `errors`, `fmt`, `io`).

---

## 2. Public API & Definitions

```go
package settle

const (
	maxIdentifierBytes = 128
	maxFeeBasisPoints  = 10_000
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

---

## 3. Component Design & Algorithms

### 3.1 `SettlementReceipt.Validate() error` (REQ-1, REQ-2, REQ-3, REQ-4)

Validates all struct fields deterministically and returns a descriptive non-nil `error` on the first violated invariant, or `nil` if all checks pass:

1. **Identifier bounds (`REQ-1`):**
   - If `len(r.TxID) == 0 || len(r.TxID) > 128`, return an error describing invalid `tx_id` length.
   - If `len(r.AccountID) == 0 || len(r.AccountID) > 128`, return an error describing invalid `account_id` length.
   - Note: `len(...)` checks byte length directly as specified (`129 bytes long` fails, `128 bytes` passes).
2. **Positive monetary amount (`REQ-2`):**
   - If `r.AmountCents <= 0`, return an error indicating `amount_cents` must be positive.
3. **Fee basis points range (`REQ-3`):**
   - If `r.FeeBps < 0 || r.FeeBps > 10_000`, return an error indicating `fee_bps` must be within `[0, 10000]`.
4. **Success (`REQ-4`):**
   - Return `nil` when all constraints hold.

### 3.2 `SettlementReceipt.NetCents() int64` (REQ-5)

Computes the net settlement amount in integer cents without any floating-point arithmetic:

```go
feeCents := (r.AmountCents * r.FeeBps) / maxFeeBasisPoints
return r.AmountCents - feeCents
```

- Uses pure `int64` multiplication and integer division (`/ 10_000`), which truncates toward zero for positive values (e.g., `105 - (105 * 100) / 10_000 == 105 - 1 == 104`).
- Strictly avoids `float32` / `float64` conversions.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)` (REQ-6, REQ-7, REQ-8)

Decodes a single JSON object from `raw` with strict schema and stream-boundary enforcement:

1. Initialize `dec := json.NewDecoder(bytes.NewReader(raw))`.
2. Configure `dec.DisallowUnknownFields()` (`REQ-6`).
3. Decode the primary value: `var r SettlementReceipt`; if `err := dec.Decode(&r); err != nil`, return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)`.
4. Enforce single-object boundary (`REQ-7`): attempt to read a subsequent token via `if tok, err := dec.Token(); err != io.EOF`:
   - If `err == nil`, a trailing JSON token was present (e.g., concatenated `{...}{...}` or trailing primitive); return `SettlementReceipt{}, fmt.Errorf("unexpected trailing JSON token %v", tok)`.
   - If `err != io.EOF`, malformed trailing data was encountered; return `SettlementReceipt{}, fmt.Errorf("trailing data after settlement receipt: %w", err)`.
5. Validate decoded receipt (`REQ-8`): `if err := r.Validate(); err != nil`, return `SettlementReceipt{}, err`.
6. Return `r, nil`.

---

## 4. Error-Handling Behavior

- No errors are discarded (`_` is never used for error returns).
- `DecodeSettlement` returns zero-value `SettlementReceipt{}` paired with a non-nil contextual error whenever JSON syntax is invalid, unknown fields appear, trailing tokens/bytes exist after the root object, or post-decode `Validate()` fails.
- `Validate()` returns clear, field-specific errors for `tx_id`, `account_id`, `amount_cents`, and `fee_bps` violations.

---

## 5. Verification Plan (`settle/receipt_test.go`)

Table-driven `go test` cases covering:
- **Validation (`Validate`)**:
  - Valid standard receipt and boundary values (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`).
  - Invalid `TxID` (`""`, 129-byte string) and invalid `AccountID` (`""`, 129-byte string).
  - Invalid `AmountCents` (`0`, `-1`) and invalid `FeeBps` (`-1`, `10_001`).
- **Exact Arithmetic (`NetCents`)**:
  - Exact division (`AmountCents: 10_000, FeeBps: 250` -> `9750`).
  - Integer truncation (`AmountCents: 105, FeeBps: 100` -> `104`).
  - Zero fee (`FeeBps: 0` -> `AmountCents`) and 100% fee (`FeeBps: 10_000` -> `0`).
- **Strict Decoding (`DecodeSettlement`)**:
  - Valid JSON payload returns populated `SettlementReceipt` and `nil` error.
  - Unknown field (`"extra":true`) returns error.
  - Trailing JSON object (`{...}{...}`) or trailing non-whitespace tokens returns error.
  - Trailing whitespace only (`{...} \n\t `) succeeds.
  - Syntactically valid JSON with invalid field values (e.g. `amount_cents: 0`) fails post-decode `Validate()`.
