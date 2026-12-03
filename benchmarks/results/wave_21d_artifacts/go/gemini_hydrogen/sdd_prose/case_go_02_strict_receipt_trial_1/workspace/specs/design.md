# design.md
# Design: Settlement Receipt Package (`settle`)

## 1. Architecture & Module Layout

The `settle` package targets **Go 1.24+** and provides deterministic, integer-exact settlement receipt modeling, domain validation, net-amount calculation, and strict JSON decoding.

### File Organization

| File | Responsibility |
| --- | --- |
| `settle/receipt.go` | Defines `SettlementReceipt`, `Validate()`, `NetCents()`, and `DecodeSettlement(raw []byte)`. |
| `settle/receipt_test.go` | Table-driven unit tests covering validation boundaries, integer truncation, strict JSON decoding, unknown fields, malformed payloads, and trailing tokens. |

### Dependencies

Only Go standard library packages are required:
- `bytes` (`bytes.NewReader`)
- `encoding/json` (`json.NewDecoder`)
- `errors` / `fmt` (descriptive error construction)
- `io` (`io.EOF` verification for trailing-token rejection)

---

## 2. Public API & Data Model

```go
package settle

// SettlementReceipt represents a single financial settlement record.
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

### Constants & Bounds

Internal package constants enforce the specification invariants:
- `maxIDLen = 128`: maximum byte length for `TxID` and `AccountID`.
- `bpsDenominator = int64(10_000)`: basis-points divisor (`100% = 10,000 bps`).

---

## 3. Algorithms & Behavior

### 3.1 `Validate() error` (Requirements R1.1–R1.5)

`Validate()` checks all receipt invariants in sequence and returns the first descriptive error encountered, or `nil` if all checks pass:

1. **Transaction ID (`R1.1`)**:
   - If `len(r.TxID) == 0 || len(r.TxID) > 128`, return a descriptive error (e.g., `tx_id length must be between 1 and 128`).
2. **Account ID (`R1.2`)**:
   - If `len(r.AccountID) == 0 || len(r.AccountID) > 128`, return a descriptive error (e.g., `account_id length must be between 1 and 128`).
3. **Amount (`R1.3`)**:
   - If `r.AmountCents <= 0`, return a descriptive error (e.g., `amount_cents must be positive`).
4. **Fee Basis Points (`R1.4`)**:
   - If `r.FeeBps < 0 || r.FeeBps > 10_000`, return a descriptive error (e.g., `fee_bps must be between 0 and 10000`).
5. **Valid Receipt (`R1.5`)**:
   - Return `nil`.

All checks are pure and side-effect-free on a value receiver.

### 3.2 `NetCents() int64` (Requirement R2.1)

`NetCents()` computes the net settlement amount using strictly `int64` arithmetic with zero floating-point operations:

```go
feeCents := (r.AmountCents * r.FeeBps) / 10_000
return r.AmountCents - feeCents
```

- Integer division truncates fractional fee cents toward zero deterministically (e.g., `(105 * 150) / 10_000 == 15750 / 10_000 == 1`, yielding `105 - 1 == 104`).
- Boundary behavior:
  - `FeeBps == 0` -> `feeCents == 0`, returns `AmountCents`.
  - `FeeBps == 10_000` -> `feeCents == AmountCents`, returns `0`.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)` (Requirements R3.1–R3.4)

`DecodeSettlement` performs strict, single-object JSON decoding followed by domain validation:

1. **Decoder Setup (`R3.1`, `R3.2`)**:
   - Create `dec := json.NewDecoder(bytes.NewReader(raw))`.
   - Call `dec.DisallowUnknownFields()` so any unmapped JSON key causes `dec.Decode` to fail.
2. **Primary Decode (`R3.1`–`R3.3`)**:
   - Decode into `var r SettlementReceipt` via `if err := dec.Decode(&r); err != nil`.
   - Empty input (`io.EOF`), malformed JSON syntax, type mismatches, or unknown fields return `(SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err))`.
3. **Trailing Token Rejection (`R3.3`)**:
   - Attempt a second decode into `var trailing any`: `err := dec.Decode(&trailing)`.
   - `json.Decoder` skips optional trailing whitespace automatically. If `err != io.EOF`, a trailing token (e.g., `{}` or scalar value) or trailing syntax error is present; return `(SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing token"))` (or wrap `err` if non-nil).
4. **Domain Validation (`R3.4`)**:
   - Call `if err := r.Validate(); err != nil`.
   - On failure, return `(SettlementReceipt{}, err)` so invalid field values never escape as a partially populated struct.
5. **Success (`R3.1`)**:
   - Return `(r, nil)`.

---

## 4. Error-Handling Guarantees

- **No discarded errors**: Every `Decode` and `Validate` error is explicitly checked and propagated; `_` is never used for error returns.
- **Zero-value on failure**: `DecodeSettlement` always returns the zero `SettlementReceipt{}` whenever any decode, trailing-token, or validation error occurs.
- **Input containment**: `DisallowUnknownFields()` prevents field smuggling, and trailing-token detection prevents concatenated JSON payloads from being silently ignored.

---

## 5. Verification Strategy (`settle/receipt_test.go`)

Unit tests in `package settle` will use table-driven cases to verify:
- **Validation (`Validate`)**: valid boundary inputs (`len == 1`, `len == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`) and invalid inputs (`len == 0`, `len == 129` for both IDs; `AmountCents == 0`, `AmountCents == -1`; `FeeBps == -1`, `FeeBps == 10_001`).
- **Exact Arithmetic (`NetCents`)**: standard fee (`10000` at `250` bps -> `9750`), truncation (`105` at `150` bps -> `104`), and `0` / `10_000` bps boundaries.
- **Strict Decoding (`DecodeSettlement`)**: valid JSON with leading/trailing whitespace, unknown fields rejected, empty/whitespace-only input rejected, malformed JSON rejected, trailing `{}` or scalar tokens rejected, and valid JSON failing `Validate()` (e.g., `amount_cents: 0`) returning zero `SettlementReceipt` and non-nil error.
