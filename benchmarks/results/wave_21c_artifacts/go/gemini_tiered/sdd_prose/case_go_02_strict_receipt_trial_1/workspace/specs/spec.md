# Specification: Settlement Receipt Package (`settle`)

## 1. Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package models financial settlement receipts, enforces strict structural and domain validation, computes net settlement amounts using exact `int64` integer arithmetic without floating-point operations, and decodes JSON payloads strictly by rejecting unknown fields and trailing tokens.

### Governance Alignment
- **Target Runtime:** Go 1.24+
- **Error Handling:** Explicit `error` return values on all fallible operations; errors MUST NOT be discarded via `_`.
- **Arithmetic Safety:** Exact `int64` integer arithmetic only; floating-point types (`float32`, `float64`) are prohibited.
- **Input Containment:** Strict JSON decoding via `json.NewDecoder` with `DisallowUnknownFields()` and trailing-token rejection.

---

## 2. Public API Contract

### Package & File Paths
- Package name: `settle`
- Implementation file: `settle/receipt.go`
- Test file: `settle/receipt_test.go`

### Public Types & Signatures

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

## 3. User Stories

### US-1: Strict Receipt Validation
As a settlement service engineer, I want to validate a `SettlementReceipt` for required identifier bounds, positive monetary amounts, and valid basis-point fees, so that malformed or out-of-range settlement records are rejected before posting to the ledger.

### US-2: Exact Integer Net Settlement Calculation
As a financial clearing operator, I want to compute the net payout in cents using exact integer arithmetic (`AmountCents - (AmountCents * FeeBps) / 10_000`), so that settlement calculations are deterministic and free of floating-point rounding drift.

### US-3: Hardened JSON Ingestion
As a payment gateway maintainer, I want `DecodeSettlement` to strictly parse a single JSON object using `DisallowUnknownFields()`, reject trailing tokens, and validate the resulting receipt, so that unexpected payload fields, concatenated JSON objects, or malformed inputs cannot bypass ingestion controls.

---

## 4. EARS Requirements

### Validation (`Validate() error`)
- **REQ-VAL-01:** WHEN `Validate()` is called on a `SettlementReceipt` with an empty `TxID` (`len(r.TxID) == 0`) or a `TxID` exceeding 128 bytes (`len(r.TxID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-02:** WHEN `Validate()` is called on a `SettlementReceipt` with an empty `AccountID` (`len(r.AccountID) == 0`) or an `AccountID` exceeding 128 bytes (`len(r.AccountID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-03:** WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-04:** WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-05:** WHEN `Validate()` is called on a `SettlementReceipt` where `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### Net Calculation (`NetCents() int64`)
- **REQ-NET-01:** WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` computed strictly with `int64` integer arithmetic.
- **REQ-NET-02:** THE SYSTEM SHALL NOT use `float32` or `float64` anywhere in `NetCents()` or package `settle`.

### Strict JSON Decoding (`DecodeSettlement(raw []byte) (SettlementReceipt, error)`)
- **REQ-DEC-01:** WHEN `DecodeSettlement(raw)` is called, THE SYSTEM SHALL construct a `json.NewDecoder` over `raw` and enable `DisallowUnknownFields()` prior to decoding.
- **REQ-DEC-02:** IF `raw` contains malformed JSON, wrong field types, or empty input, THEN THE SYSTEM SHALL return a zero-value `SettlementReceipt{}` and a non-nil descriptive `error`.
- **REQ-DEC-03:** IF `raw` contains any JSON object property not defined on `SettlementReceipt` (`tx_id`, `account_id`, `amount_cents`, `fee_bps`), THEN THE SYSTEM SHALL reject the payload and return a zero-value `SettlementReceipt{}` and a non-nil `error`.
- **REQ-DEC-04:** WHEN the primary JSON value has been decoded, THE SYSTEM SHALL attempt to read a subsequent token from the decoder and, IF the result is not `io.EOF`, THE SYSTEM SHALL return a zero-value `SettlementReceipt{}` and a non-nil descriptive `error` rejecting trailing tokens.
- **REQ-DEC-05:** WHEN JSON decoding and trailing-token checks succeed, THE SYSTEM SHALL invoke `Validate()` on the decoded `SettlementReceipt`; IF `Validate()` returns a non-nil error, THEN THE SYSTEM SHALL return a zero-value `SettlementReceipt{}` and that `error`.
- **REQ-DEC-06:** WHEN JSON decoding, trailing-token checks, and `Validate()` all succeed, THE SYSTEM SHALL return the populated `SettlementReceipt` and `nil`.

### Code Quality & Verification
- **REQ-QUAL-01:** THE SYSTEM SHALL NOT discard any `error` value using the blank identifier `_`.
- **REQ-QUAL-02:** THE SYSTEM SHALL provide comprehensive table-driven unit tests in `settle/receipt_test.go` covering valid paths, boundary values, arithmetic truncation, validation failures, unknown fields, malformed JSON, and trailing tokens.

---

## 5. Acceptance Scenarios

#### Scenario: Valid settlement receipt passes validation and computes exact net cents
- **GIVEN** a `SettlementReceipt` with `TxID: "tx-001"`, `AccountID: "acct-42"`, `AmountCents: 100_000`, and `FeeBps: 250`
- **WHEN** `Validate()` and `NetCents()` are invoked
- **THEN** `Validate()` returns `nil`
- **AND** `NetCents()` returns `97_500` (`100_000 - (100_000 * 250) / 10_000`)

#### Scenario: Boundary values for identifier length and fee basis points are accepted
- **GIVEN** a `SettlementReceipt` with `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents: 1`, and `FeeBps: 0`
- **WHEN** `Validate()` and `NetCents()` are invoked
- **THEN** `Validate()` returns `nil` and `NetCents()` returns `1`
- **AND GIVEN** the same receipt with `FeeBps: 10_000`
- **WHEN** `Validate()` and `NetCents()` are invoked
- **THEN** `Validate()` returns `nil` and `NetCents()` returns `0`

#### Scenario: Integer division truncates fractional fee cents without floating-point rounding
- **GIVEN** a `SettlementReceipt` with `AmountCents: 101` and `FeeBps: 333`
- **WHEN** `NetCents()` is invoked
- **THEN** the fee is computed as `(101 * 333) / 10_000 == 3` via exact `int64` division
- **AND** `NetCents()` returns `98`

#### Scenario: Invalid TxID or AccountID is rejected by Validate
- **GIVEN** a `SettlementReceipt` with `TxID: ""` or `len(TxID) == 129`, or `AccountID: ""` or `len(AccountID) == 129`
- **WHEN** `Validate()` is invoked
- **THEN** `Validate()` returns a non-nil descriptive `error`

#### Scenario: Non-positive AmountCents is rejected by Validate
- **GIVEN** a `SettlementReceipt` with `AmountCents: 0` or `AmountCents: -500`
- **WHEN** `Validate()` is invoked
- **THEN** `Validate()` returns a non-nil descriptive `error`

#### Scenario: Out-of-range FeeBps is rejected by Validate
- **GIVEN** a `SettlementReceipt` with `FeeBps: -1` or `FeeBps: 10_001`
- **WHEN** `Validate()` is invoked
- **THEN** `Validate()` returns a non-nil descriptive `error`

#### Scenario: DecodeSettlement parses valid JSON payload with trailing whitespace
- **GIVEN** `raw` containing `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150} \n`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns the populated `SettlementReceipt{TxID: "tx-1", AccountID: "acct-1", AmountCents: 5000, FeeBps: 150}` and `nil` error

#### Scenario: DecodeSettlement rejects unknown JSON fields
- **GIVEN** `raw` containing `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero-value `SettlementReceipt{}` and a non-nil `error`

#### Scenario: DecodeSettlement rejects trailing JSON tokens or garbage
- **GIVEN** `raw` containing `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150}{"tx_id":"tx-2"}` or `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150} trailing`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero-value `SettlementReceipt{}` and a non-nil `error`

#### Scenario: DecodeSettlement rejects empty or malformed JSON
- **GIVEN** `raw` containing `[]byte("")` or `[]byte("{invalid")`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero-value `SettlementReceipt{}` and a non-nil `error`

#### Scenario: DecodeSettlement rejects syntactically valid JSON that fails domain validation
- **GIVEN** `raw` containing `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":0,"fee_bps":100}`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero-value `SettlementReceipt{}` and a non-nil `error` from `Validate()`
