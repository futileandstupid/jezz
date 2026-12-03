# design.md
# Design: Settlement Receipt Package (`settle`)

## 1. Architecture & Module Layout

The `settle` package is a self-contained Go 1.24+ domain package with zero third-party dependencies (standard library only: `bytes`, `encoding/json`, `errors`, `fmt`, `io`).

### File Layout

- `settle/receipt.go`: Public types, constants, validation logic, exact integer net-payout calculation, and strict JSON decoding.
- `settle/receipt_test.go`: Table-driven unit test suite covering decoding, unknown-field rejection, trailing-token rejection, boundary validation, and exact integer arithmetic.

### Package Constants (Unexported)

```go
const (
	maxIDBytes     = 128
	maxFeeBps       = 10_000
	bpsDenominator = 10_000
)
```

---

## 2. Public API Definitions

All public symbols and struct tags match `spec.md` verbatim:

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

---

## 3. Algorithms & Behavior

### 3.1 `Validate() error`

Checks domain invariants in deterministic order and returns a descriptive `error` on the first violation, or `nil` if all checks pass:

1. **Transaction ID (`REQ-1.1`)**:
   - If `len(r.TxID) == 0 || len(r.TxID) > maxIDBytes` (128 bytes), return an error (e.g., `fmt.Errorf("tx_id length %d must be between 1 and %d bytes", len(r.TxID), maxIDBytes)`).
2. **Account ID (`REQ-1.2`)**:
   - If `len(r.AccountID) == 0 || len(r.AccountID) > maxIDBytes` (128 bytes), return an error (e.g., `fmt.Errorf("account_id length %d must be between 1 and %d bytes", len(r.AccountID), maxIDBytes)`).
3. **Amount (`REQ-2.1`)**:
   - If `r.AmountCents <= 0`, return an error (e.g., `fmt.Errorf("amount_cents %d must be greater than 0", r.AmountCents)`).
4. **Fee Basis Points (`REQ-2.2`)**:
   - If `r.FeeBps < 0 || r.FeeBps > maxFeeBps` (10,000), return an error (e.g., `fmt.Errorf("fee_bps %d must be between 0 and %d", r.FeeBps, maxFeeBps)`).
5. **Valid (`REQ-2.3`)**:
   - Return `nil`.

### 3.2 `NetCents() int64`

Computes the net settlement payout using exact `int64` integer arithmetic (`REQ-3.1`) with no floating-point conversions:

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- Integer division truncates fractional basis points toward zero before subtracting from `AmountCents`.
- Example: for `AmountCents = 101` and `FeeBps = 333`, `(101 * 333) / 10_000 = 33633 / 10_000 = 3`, returning `101 - 3 = 98`.
- Total cents are strictly conserved (`NetCents + feeCents == AmountCents`).

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Performs strict single-object JSON decoding followed by trailing-token detection and domain validation:

1. **Decoder setup (`REQ-4.1`)**:
   - Construct `dec := json.NewDecoder(bytes.NewReader(raw))`.
   - Call `dec.DisallowUnknownFields()` so any JSON key not matching `tx_id`, `account_id`, `amount_cents`, or `fee_bps` fails decoding (`REQ-4.2`).
2. **Primary object decode (`REQ-4.4`)**:
   - Decode into `var receipt SettlementReceipt`: `if err := dec.Decode(&receipt); err != nil { return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err) }`.
   - Empty input (`io.EOF`), malformed JSON syntax, type mismatches, and unknown fields all return a zero `SettlementReceipt{}` and a wrapped error.
3. **Trailing token rejection (`REQ-4.3`)**:
   - Attempt a second decode into `var trailing any`: `err := dec.Decode(&trailing)`.
   - `json.Decoder` skips any trailing whitespace before checking the next token. Therefore:
     - If `errors.Is(err, io.EOF)`: only whitespace remained after the first JSON object; proceed.
     - If `err == nil`: a second JSON value/token was present; return `SettlementReceipt{}, errors.New("decode settlement: trailing JSON token")`.
     - Otherwise (`err != nil` and not `io.EOF`): malformed trailing bytes were present; return `SettlementReceipt{}, fmt.Errorf("decode settlement: trailing data: %w", err)`.
4. **Domain validation (`REQ-4.4`, `REQ-4.5`)**:
   - Call `if err := receipt.Validate(); err != nil { return SettlementReceipt{}, err }`.
   - This also rejects valid JSON literals like `null` (which decode into zero-value `SettlementReceipt{}` and fail `Validate()`).
5. **Success (`REQ-4.5`)**:
   - Return `receipt, nil`.

---

## 4. Error-Handling Matrix

| Condition | Function | Return Value |
| --- | --- | --- |
| Empty `raw` or `io.EOF` | `DecodeSettlement` | `SettlementReceipt{}`, wrapped `io.EOF` error |
| Malformed JSON syntax / wrong field type | `DecodeSettlement` | `SettlementReceipt{}`, wrapped `encoding/json` error |
| Unknown JSON field | `DecodeSettlement` | `SettlementReceipt{}`, `DisallowUnknownFields` error |
| Trailing JSON token (e.g., `{...}{...}`) | `DecodeSettlement` | `SettlementReceipt{}`, descriptive trailing-token error |
| Trailing non-whitespace garbage | `DecodeSettlement` | `SettlementReceipt{}`, wrapped trailing-data error |
| Trailing whitespace only (e.g., `  \n`) | `DecodeSettlement` | Valid `SettlementReceipt`, `nil` (if `Validate()` passes) |
| `TxID` len `0` or `> 128` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (for decode), descriptive error |
| `AccountID` len `0` or `> 128` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (for decode), descriptive error |
| `AmountCents <= 0` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (for decode), descriptive error |
| `FeeBps < 0` or `> 10_000` | `Validate` / `DecodeSettlement` | `SettlementReceipt{}` (for decode), descriptive error |

All returned errors are explicitly checked and propagated; no error values are discarded with `_`.

---

## 5. Verification Plan (`settle/receipt_test.go`)

Run via `go test ./settle/...` (`REQ-5.1`), using table-driven tests:

1. **`TestDecodeSettlement_Valid`**:
   - Standard valid payload (`tx-100`, `acct-42`, `10000`, `250`) -> exact struct + `NetCents() == 9750`.
   - Valid payload with trailing whitespace (`"  \n"`) -> succeeds.
2. **`TestDecodeSettlement_Errors`**:
   - Unknown field (`"extra":1`) -> error.
   - Trailing JSON object (`{...}{...}`) and trailing scalar (`{...} 123`) -> error.
   - Trailing non-JSON garbage (`{...} abc`) -> error.
   - Empty input (`""`), whitespace-only input (`"   "`), `"null"`, malformed JSON -> error.
   - Valid JSON syntax failing `Validate()` -> error.
3. **`TestSettlementReceipt_Validate`**:
   - Boundary `TxID` lengths: `0` (error), `1` (ok), `128` (ok), `129` (error).
   - Boundary `AccountID` lengths: `0` (error), `1` (ok), `128` (ok), `129` (error).
   - `AmountCents`: `-1` (error), `0` (error), `1` (ok).
   - `FeeBps`: `-1` (error), `0` (ok), `10_000` (ok), `10_001` (error).
4. **`TestSettlementReceipt_NetCents`**:
   - `AmountCents: 10000, FeeBps: 250` -> `9750`.
   - `AmountCents: 101, FeeBps: 333` -> `98` (verifies integer division truncation).
   - `AmountCents: 500, FeeBps: 0` -> `500`.
   - `AmountCents: 500, FeeBps: 10000` -> `0`.
