# Design Document: `settle` Settlement Receipt Package

## 1. Architecture & Module Overview

The `settle` package is a self-contained Go 1.24+ library with zero third-party dependencies. It provides strict JSON ingestion, domain validation, and exact integer monetary arithmetic for settlement receipts.

### File Layout

- `settle/receipt.go` — Production implementation containing `SettlementReceipt`, domain validation (`Validate`), exact integer net calculation (`NetCents`), and strict JSON decoding (`DecodeSettlement`).
- `settle/receipt_test.go` — Unit test suite using Go's standard `testing` package covering normal flows, boundary conditions, malformed inputs, and exact arithmetic.

### Dependencies

Only Go standard library packages are used:
- `bytes` (`bytes.NewReader`)
- `encoding/json` (`json.NewDecoder`, `DisallowUnknownFields`)
- `errors` (`errors.Is`)
- `fmt` (`fmt.Errorf`)
- `io` (`io.EOF`)

### Internal Constants

Unexported package constants avoid magic numbers while keeping the exported API surface minimal and exact:

```go
const (
	maxIDLength = 128
	maxFeeBps   = 10_000
)
```

---

## 2. Public API Specification

All exported types, struct fields, JSON tags, method receivers, and function signatures match `spec.md` verbatim:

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

- **Value Receivers**: Both `Validate()` and `NetCents()` use value receivers `(r SettlementReceipt)` because `SettlementReceipt` is a small, immutable value object and neither method mutates receiver state.
- **JSON Field Mapping**: Struct tags strictly bind `tx_id`, `account_id`, `amount_cents`, and `fee_bps`.

---

## 3. Algorithms & Control Flow

### 3.1 `Validate() error`

Performs deterministic sequential checks in fixed order, returning immediately on the first violation:

1. **Transaction ID bounds** (`REQ-2.1`): Check `len(r.TxID) == 0 || len(r.TxID) > maxIDLength`. If violated, return a descriptive error stating `tx_id` must be between 1 and 128 bytes.
2. **Account ID bounds** (`REQ-2.2`): Check `len(r.AccountID) == 0 || len(r.AccountID) > maxIDLength`. If violated, return a descriptive error stating `account_id` must be between 1 and 128 bytes.
3. **Positive amount** (`REQ-2.3`): Check `r.AmountCents <= 0`. If violated, return a descriptive error stating `amount_cents` must be positive.
4. **Fee basis points range** (`REQ-2.4`): Check `r.FeeBps < 0 || r.FeeBps > maxFeeBps`. If violated, return a descriptive error stating `fee_bps` must be between 0 and 10000.
5. **Valid receipt** (`REQ-2.5`): Return `nil`.

### 3.2 `NetCents() int64`

Computes the net settlement amount using purely `int64` integer arithmetic (`REQ-3.1`–`REQ-3.3`):

```go
feeCents := (r.AmountCents * r.FeeBps) / maxFeeBps
return r.AmountCents - feeCents
```

- **No Floating Point**: Neither `float32` nor `float64` is used anywhere in the calculation.
- **Exact Conservation & Truncation**: Integer division truncates fractional fee cents toward zero (e.g., `(1001 * 333) / 10_000 = 33`, yielding `1001 - 33 = 968`).
- **Boundary Behavior**:
  - `FeeBps == 0` -> `feeCents = 0`, returns `r.AmountCents`.
  - `FeeBps == 10_000` -> `feeCents = r.AmountCents`, returns `0`.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Executes a three-stage ingestion pipeline (`REQ-4.1`–`REQ-4.6`):

1. **Strict JSON Decode**:
   - Construct `dec := json.NewDecoder(bytes.NewReader(raw))`.
   - Configure `dec.DisallowUnknownFields()` so any undeclared JSON key causes `Decode` to fail.
   - Decode into `var receipt SettlementReceipt`.
   - If `err := dec.Decode(&receipt); err != nil`, return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)`.
2. **Trailing Token & Data Rejection**:
   - Attempt a second decode into `var trailing any`: `err := dec.Decode(&trailing)`.
   - If `err == nil`, a second JSON value was present after the first object; return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: unexpected trailing JSON token")`.
   - If `!errors.Is(err, io.EOF)`, non-whitespace trailing garbage was present; return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: unexpected trailing data: %w", err)`.
   - If `errors.Is(err, io.EOF)`, only harmless trailing whitespace (or EOF) remained; proceed.
3. **Domain Validation**:
   - Call `if err := receipt.Validate(); err != nil`, and return `SettlementReceipt{}, err`.
   - Otherwise return `receipt, nil`.

Note on JSON `null` input: `dec.Decode(&receipt)` leaves `receipt` as the zero value with no decode error, after which `receipt.Validate()` rejects it because `TxID` is empty, returning a zero `SettlementReceipt` and a validation error.

---

## 4. Error Handling Policy

- **No Discarded Errors**: Every returned `error` value is explicitly checked and handled; `_` is never used to ignore an error (`REQ-4.6`).
- **Zero-Value Return on Failure**: Whenever `DecodeSettlement` returns a non-nil `error`, the returned `SettlementReceipt` is always the zero value `SettlementReceipt{}` so callers cannot accidentally process partially decoded or invalid data.
- **Descriptive & Wrapped Errors**:
  - JSON decoding errors and trailing syntax errors are wrapped with `%w` (`fmt.Errorf`) to preserve the underlying `encoding/json` or `io` error chain.
  - Validation errors include the offending field name and actual invalid value or length for clear diagnostics.

---

## 5. Verification & Test Plan (`settle/receipt_test.go`)

Unit tests are organized as table-driven tests using Go's `testing` package (`go test ./...`):

1. **`TestDecodeSettlement_Valid`**:
   - Standard payload (`tx-001`, `acct-42`, `10000`, `250`) decodes cleanly and yields `NetCents() == 9750`.
   - Payload with trailing whitespace (`   \n\t`) decodes cleanly.
   - Boundary valid payload (`len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0` and `FeeBps == 10000`).
2. **`TestDecodeSettlement_Errors`**:
   - Unknown JSON field (`"extra": true`) rejected with zero `SettlementReceipt`.
   - Trailing second JSON object (`{...} {"tx_id":"tx-002"}`) rejected.
   - Trailing non-JSON garbage (`{...} garbage`) rejected.
   - Empty input (`""`), whitespace-only input, malformed JSON (`{`), JSON `null`, and wrong field types (e.g., string for `amount_cents`) rejected.
   - Syntactically valid JSON failing domain validation (e.g., `amount_cents: 0`, `fee_bps: 10001`) rejected with zero `SettlementReceipt`.
3. **`TestSettlementReceipt_Validate`**:
   - `TxID` lengths: `0` (err), `1` (ok), `128` (ok), `129` (err).
   - `AccountID` lengths: `0` (err), `1` (ok), `128` (ok), `129` (err).
   - `AmountCents`: `-100` (err), `0` (err), `1` (ok).
   - `FeeBps`: `-1` (err), `0` (ok), `250` (ok), `10000` (ok), `10001` (err).
4. **`TestSettlementReceipt_NetCents`**:
   - Standard calculation: `AmountCents: 10000, FeeBps: 250` -> `9750`.
   - Truncating integer division: `AmountCents: 1001, FeeBps: 333` -> `968`.
   - Zero fee bound: `AmountCents: 1001, FeeBps: 0` -> `1001`.
   - Full fee bound: `AmountCents: 1001, FeeBps: 10000` -> `0`.
   - Large cent amount without floating-point precision loss (e.g., `AmountCents: 100_000_000_000_001, FeeBps: 1` -> `99_990_000_000_001`).
