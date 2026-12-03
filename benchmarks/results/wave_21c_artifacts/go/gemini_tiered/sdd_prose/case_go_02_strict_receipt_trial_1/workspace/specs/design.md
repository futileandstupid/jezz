# Design Document: Settlement Receipt Package (`settle`)

## 1. Architecture Overview

The `settle` package is a cohesive, dependency-free Go 1.24+ library responsible for modeling, validating, calculating net payouts for, and strictly decoding financial settlement receipts.

### Module Layout

```
settle/
├── receipt.go       # Core domain type, validation, exact integer net calculation, and strict JSON decoder
└── receipt_test.go  # Comprehensive table-driven unit test suite
```

### Dependencies

Standard library only:
- `bytes` (`bytes.NewReader`)
- `encoding/json` (`json.NewDecoder`, `DisallowUnknownFields`)
- `errors` (`errors.Is`)
- `fmt` (`fmt.Errorf`)
- `io` (`io.EOF`)

No third-party dependencies and no floating-point types (`float32`, `float64`) are used anywhere in the package.

### Architectural Principles
1. **Specification Primacy:** Exact package path (`settle`), struct/field names, JSON tags, and method/function signatures match `spec.md` verbatim.
2. **Exact Integer Arithmetic:** All monetary and basis-point calculations use `int64` exclusively so total cents are deterministic and free of floating-point rounding drift.
3. **Strict Input Containment:** JSON ingestion enforces single-object decoding, unknown-field rejection (`DisallowUnknownFields()`), trailing-token rejection, and domain validation before returning a populated receipt.
4. **Explicit Error Handling:** Every fallible operation returns an explicit `error`, and no error or token value is discarded via `_`.

---

## 2. Public API Definitions

File: `settle/receipt.go`

```go
package settle

// SettlementReceipt represents a single financial settlement instruction.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate verifies that all SettlementReceipt fields satisfy domain constraints.
func (r SettlementReceipt) Validate() error

// NetCents computes the exact net settlement payout in cents using integer arithmetic.
func (r SettlementReceipt) NetCents() int64

// DecodeSettlement strictly decodes a single JSON object into a validated SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error)
```

### Internal Constants

Unexported constants keep domain bounds explicit and avoid magic numbers:

```go
const (
	maxIdentifierBytes = 128
	maxFeeBps          = 10_000
	bpsDenominator     = 10_000
)
```

---

## 3. Component & Algorithm Design

### 3.1 `Validate() error`

Enforces structural and domain invariants in a deterministic check sequence (REQ-VAL-01 through REQ-VAL-05):

1. **Transaction ID (`TxID`):**
   - Reject if `len(r.TxID) == 0` or `len(r.TxID) > maxIdentifierBytes` (`128` bytes).
   - Note: `len(string)` in Go measures byte length, directly satisfying the `len(r.TxID)` byte-bound requirement.
2. **Account ID (`AccountID`):**
   - Reject if `len(r.AccountID) == 0` or `len(r.AccountID) > maxIdentifierBytes` (`128` bytes).
3. **Gross Amount (`AmountCents`):**
   - Reject if `r.AmountCents <= 0`.
4. **Fee Basis Points (`FeeBps`):**
   - Reject if `r.FeeBps < 0` or `r.FeeBps > maxFeeBps` (`10_000`).
5. **Success:**
   - Return `nil` when all checks pass.

Each failure returns a descriptive `error` via `fmt.Errorf` naming the offending field and constraint violation.

### 3.2 `NetCents() int64`

Computes the exact net settlement amount in integer cents (REQ-NET-01, REQ-NET-02):

```go
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}
```

- **Exactness:** Uses `int64` multiplication followed by `int64` division by `10_000`.
- **Truncation Semantics:** Go integer division truncates toward zero. For valid receipts (`AmountCents > 0`, `0 <= FeeBps <= 10_000`), fractional fee cents are truncated down (e.g., `(101 * 333) / 10_000 == 3`, yielding `NetCents() == 98`).
- **Conservation:** `feeCents + NetCents() == r.AmountCents` holds identically for every receipt.
- **No Floats:** Neither `float32` nor `float64` is referenced.

### 3.3 `DecodeSettlement(raw []byte) (SettlementReceipt, error)`

Implements a 4-stage hardened decoding pipeline (REQ-DEC-01 through REQ-DEC-06):

```go
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}

	tok, err := dec.Token()
	if err == nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: unexpected trailing JSON token %v", tok)
	}
	if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: invalid trailing data: %w", err)
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return receipt, nil
}
```

#### Stage-by-Stage Behavior
1. **Decoder Configuration:** Wraps `raw` in `bytes.NewReader(raw)`, constructs `json.NewDecoder`, and invokes `dec.DisallowUnknownFields()` before reading any tokens.
2. **Primary Value Decode:** Calls `dec.Decode(&receipt)`. Rejects empty input (`io.EOF`), malformed JSON syntax, wrong JSON types (e.g., string for `amount_cents`, array/primitive root), and any JSON object property outside `{tx_id, account_id, amount_cents, fee_bps}`.
3. **Trailing Token Rejection:** Calls `dec.Token()` after the first JSON value:
   - Whitespace-only trailing bytes (spaces, tabs, newlines) are skipped by `encoding/json` and yield `io.EOF` (accepted).
   - A second valid JSON value/token (e.g., concatenated `{...}{...}`, trailing `null`, number, or string) yields `err == nil` with `tok` populated -> rejected with a descriptive error.
   - Trailing non-JSON garbage (e.g., `{...} trailing`) yields a non-`io.EOF` syntax error -> rejected with wrapped error.
4. **Domain Validation:** Calls `receipt.Validate()`. This also rejects valid JSON `null` (which leaves `receipt` at its zero value) as well as syntactically valid JSON with invalid field values. On failure, returns `SettlementReceipt{}` and the validation error.

---

## 4. Error Handling Matrix

| Function | Failure Condition | Returned Value | Error Behavior |
| :--- | :--- | :--- | :--- |
| `Validate()` | `len(TxID) == 0` or `> 128` | `error` | Descriptive error indicating `tx_id` length must be 1..128 bytes |
| `Validate()` | `len(AccountID) == 0` or `> 128` | `error` | Descriptive error indicating `account_id` length must be 1..128 bytes |
| `Validate()` | `AmountCents <= 0` | `error` | Descriptive error indicating `amount_cents` must be positive |
| `Validate()` | `FeeBps < 0` or `> 10_000` | `error` | Descriptive error indicating `fee_bps` must be in `[0, 10000]` |
| `DecodeSettlement()` | Empty input or malformed JSON | `SettlementReceipt{}, err` | Wrapped `json.Decoder.Decode` error |
| `DecodeSettlement()` | Wrong field type | `SettlementReceipt{}, err` | Wrapped `*json.UnmarshalTypeError` |
| `DecodeSettlement()` | Unknown JSON property | `SettlementReceipt{}, err` | Wrapped `DisallowUnknownFields()` error |
| `DecodeSettlement()` | Concatenated JSON / trailing token | `SettlementReceipt{}, err` | Descriptive error citing unexpected trailing token |
| `DecodeSettlement()` | Trailing non-JSON garbage | `SettlementReceipt{}, err` | Wrapped syntax error from `dec.Token()` |
| `DecodeSettlement()` | Fails `Validate()` (incl. JSON `null`) | `SettlementReceipt{}, err` | Exact `error` returned by `Validate()` |

All error return paths from `DecodeSettlement` return a zero-value `SettlementReceipt{}` so callers never receive partially populated state on error.

---

## 5. Verification & Test Strategy (`settle/receipt_test.go`)

Table-driven unit tests using Go's `testing` package (`t.Run`) will verify all requirements and acceptance scenarios:

1. **`TestSettlementReceiptValidate`:**
   - Valid nominal receipt (`tx-001`, `acct-42`, `100_000`, `250`).
   - Boundary valid values: `len(TxID) == 1`, `len(TxID) == 128`, `len(AccountID) == 1`, `len(AccountID) == 128`, `AmountCents == 1`, `FeeBps == 0`, `FeeBps == 10_000`.
   - Invalid `TxID`: empty string (`""`), `129` bytes.
   - Invalid `AccountID`: empty string (`""`), `129` bytes.
   - Invalid `AmountCents`: `0`, `-1`, `-500`.
   - Invalid `FeeBps`: `-1`, `10_001`.

2. **`TestSettlementReceiptNetCents`:**
   - Nominal exact fee: `AmountCents: 100_000, FeeBps: 250` -> `97_500`.
   - Zero fee: `AmountCents: 1, FeeBps: 0` -> `1`.
   - Full fee: `AmountCents: 1, FeeBps: 10_000` -> `0`.
   - Integer truncation: `AmountCents: 101, FeeBps: 333` -> `98` (fee `3`).
   - Sub-cent fee truncates to zero: `AmountCents: 1, FeeBps: 9_999` -> `1`.

3. **`TestDecodeSettlement`:**
   - Valid compact JSON payload.
   - Valid JSON payload with trailing spaces and newline (` \n`).
   - Unknown field (`"extra": true`) rejected.
   - Concatenated JSON objects (`{...}{"tx_id":"tx-2"}`) rejected.
   - Trailing non-JSON garbage (`{...} trailing`) rejected.
   - Trailing JSON primitive (`{...} null`) rejected.
   - Empty input (`[]byte("")`) and whitespace-only input rejected.
   - Malformed JSON (`[]byte("{invalid")`) rejected.
   - Wrong field type (`"amount_cents": "5000"`) rejected.
   - JSON `null` rejected.
   - Syntactically valid JSON failing domain validation (`"amount_cents": 0`) rejected.
   - Assert on every error case that the returned `SettlementReceipt` equals the zero value `SettlementReceipt{}` and `err != nil`.

4. **Command Verification:**
   - `go test -v -race ./...`
   - `go vet ./...`
