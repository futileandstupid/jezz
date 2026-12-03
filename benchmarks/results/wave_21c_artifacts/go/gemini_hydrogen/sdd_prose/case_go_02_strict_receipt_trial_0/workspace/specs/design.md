# Design Document: `settle` Package

## 1. Overview

- **Target Runtime:** Go 1.24+
- **Package Path:** `settle`
- **Deliverables:**
  - `settle/receipt.go` — Data model, strict JSON decoder, field validator, and exact integer net settlement calculation.
  - `settle/receipt_test.go` — Unit test suite covering valid flows, boundary conditions, validation failures, and strict JSON decoding.

This design translates `spec.md` into a self-contained Go package with zero external dependencies beyond the Go standard library.

---

## 2. Module Architecture & Dependencies

### 2.1 File Layout

```
settle/
├── receipt.go       # SettlementReceipt type, DecodeSettlement, Validate, NetCents
└── receipt_test.go  # Comprehensive unit tests (go test ./settle/...)
```

### 2.2 Standard Library Dependencies

- `bytes`: Wraps `raw []byte` in `bytes.NewReader(raw)` for `json.NewDecoder`.
- `encoding/json`: Provides `json.NewDecoder` with `DisallowUnknownFields()` and token/stream decoding.
- `errors`: Provides `errors.Is` (to check `io.EOF`) and error construction.
- `fmt`: Formats descriptive contextual error messages.
- `io`: Provides `io.EOF` for verifying end-of-stream after decoding a single JSON object.

### 2.3 Internal Constants

| Constant | Type | Value | Purpose |
|---|---|---|---|
| `maxIDLength` | `int` | `128` | Maximum allowed byte length for `TxID` and `AccountID` (REQ-4). |
| `bpsDenominator` | `int64` | `10_000` | Basis points divisor (`100% = 10,000 bps`) for fee validation and `NetCents` (REQ-6, REQ-7). |

---

## 3. Public API Definitions

All exported identifiers in `settle/receipt.go` match `spec.md` verbatim:

```go
package settle

// SettlementReceipt represents a single settlement payload with exact cent and basis-point fields.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate checks that all fields of SettlementReceipt satisfy domain invariants.
func (r SettlementReceipt) Validate() error

// NetCents computes the exact net settlement amount in cents using integer arithmetic.
func (r SettlementReceipt) NetCents() int64

// DecodeSettlement strictly decodes a single JSON object into a validated SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error)
```

---

## 4. Algorithms & Control Flow

### 4.1 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Satisfies **REQ-1**, **REQ-2**, and **REQ-3**.

1. **Initialize Decoder:**
   - Construct `dec := json.NewDecoder(bytes.NewReader(raw))`.
   - Call `dec.DisallowUnknownFields()` to reject any JSON key not mapped to a `SettlementReceipt` struct field.
2. **Decode Primary Object:**
   - Declare `var receipt SettlementReceipt`.
   - Call `if err := dec.Decode(&receipt); err != nil` and return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)`.
   - This rejects empty input (`io.EOF`), malformed JSON syntax, type mismatches (e.g., string or float for `int64` fields), and unknown fields.
3. **Reject Trailing Tokens / Non-Whitespace Data:**
   - Call `_, err := dec.Token()` (or `var trailing any; err := dec.Decode(&trailing)`).
   - If `err == nil`, a second JSON value/token is present; return `SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing JSON token")`.
   - If `!errors.Is(err, io.EOF)`, trailing malformed bytes are present; return `SettlementReceipt{}, fmt.Errorf("decode settlement receipt: trailing data: %w", err)`.
   - Trailing whitespace alone yields `io.EOF` and is accepted.
4. **Post-Decode Domain Validation:**
   - Call `if err := receipt.Validate(); err != nil` and return `SettlementReceipt{}, err`.
5. **Return Result:**
   - Return `receipt, nil`.

### 4.2 `(r SettlementReceipt) Validate() error`

Satisfies **REQ-4**, **REQ-5**, and **REQ-6**.

Checks are evaluated sequentially with early returns on the first violation:

1. **Transaction ID (`TxID`):**
   - If `len(r.TxID) == 0 || len(r.TxID) > maxIDLength` (`128`), return an error stating `tx_id` must be between 1 and 128 bytes.
2. **Account ID (`AccountID`):**
   - If `len(r.AccountID) == 0 || len(r.AccountID) > maxIDLength` (`128`), return an error stating `account_id` must be between 1 and 128 bytes.
3. **Amount (`AmountCents`):**
   - If `r.AmountCents <= 0`, return an error stating `amount_cents` must be positive.
4. **Fee Basis Points (`FeeBps`):**
   - If `r.FeeBps < 0 || r.FeeBps > bpsDenominator` (`10_000`), return an error stating `fee_bps` must be between 0 and 10000.
5. **Valid:**
   - Return `nil`.

### 4.3 `(r SettlementReceipt) NetCents() int64`

Satisfies **REQ-7** and **Article III (Exact Financial & Integer Arithmetic)**.

```go
return r.AmountCents - (r.AmountCents*r.FeeBps)/bpsDenominator
```

- Uses strictly `int64` multiplication and integer division (`/`), with zero floating-point types or conversions.
- For validated receipts (`AmountCents > 0`, `0 <= FeeBps <= 10_000`), `(r.AmountCents * r.FeeBps) / 10_000` truncates fractional cents toward zero (e.g., `(101 * 250) / 10_000 == 2`, yielding `101 - 2 == 99`).

---

## 5. Error Handling Behavior

- **No Ignored Errors:** Every `error` returned by `dec.Decode`, `dec.Token`, and `Validate` is explicitly checked and propagated; `_` is never used to discard errors.
- **Zero-Value Return on Failure:** `DecodeSettlement` always returns `SettlementReceipt{}, err` on any decoding, trailing-token, or validation error so callers never observe a partially populated or unvalidated receipt alongside a non-nil error.
- **Descriptive Messages:** Each validation rule and decode failure produces a distinct, human-readable error message identifying the failing constraint or wrapping the underlying `encoding/json` error with `%w`.

---

## 6. Verification & Test Plan (`settle/receipt_test.go`)

Satisfies **REQ-8** (`go test ./settle/...`). Tests will use table-driven `t.Run` subtests covering:

1. **Valid Decode & Net Calculation:**
   - Standard payload `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}` -> `NetCents() == 9750`.
   - Payload with trailing whitespace (e.g., spaces/newlines) succeeds.
2. **Strict JSON Decoding Rejections:**
   - Unknown field (`"extra":"bad"`) -> non-nil error.
   - Malformed JSON (truncated brace, invalid syntax, empty input) -> non-nil error.
   - Wrong field type (e.g., float or string for `amount_cents` / `fee_bps`) -> non-nil error.
   - Trailing JSON token (`{...} {}`) -> non-nil error.
   - Trailing non-whitespace garbage (`{...} trailing`) -> non-nil error.
3. **Validation Boundaries & Failures (`Validate` and `DecodeSettlement`):**
   - `TxID` length `0` (empty) and `129` -> non-nil error; length `1` and `128` -> `nil`.
   - `AccountID` length `0` (empty) and `129` -> non-nil error; length `1` and `128` -> `nil`.
   - `AmountCents` `0` and `-100` -> non-nil error; `1` -> `nil`.
   - `FeeBps` `-1` and `10_001` -> non-nil error; `0` and `10_000` -> `nil`.
4. **Exact Integer Arithmetic (`NetCents`):**
   - Truncation case: `AmountCents: 101, FeeBps: 250` -> `99`.
   - Zero fee boundary: `AmountCents: 5000, FeeBps: 0` -> `5000`.
   - Full fee boundary: `AmountCents: 5000, FeeBps: 10_000` -> `0`.
