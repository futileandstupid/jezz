# Specification: Settlement Receipt Package (`settle`)

## Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` and verified in `settle/receipt_test.go`. The package provides strict JSON decoding, domain validation, and exact integer fee/net-amount computation for settlement receipts without floating-point arithmetic.

---

## Public Module, Type, and Function Signatures

- **Package**: `settle`
- **Files**:
  - `settle/receipt.go`
  - `settle/receipt_test.go`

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

## Persona User Stories

### Story 1: Strict Settlement Payload Ingestion
As a **payment settlement service**, I want to decode raw JSON bytes into a `SettlementReceipt` using strict field checking and trailing-token rejection, so that malformed payloads or unexpected fields are rejected before processing.

### Story 2: Receipt Field Validation
As a **ledger integrity engineer**, I want `SettlementReceipt.Validate()` to enforce identifier bounds, positive monetary amounts, and valid basis-point fee ranges, so that invalid settlement records cannot enter downstream accounting.

### Story 3: Exact Integer Net Settlement Calculation
As a **financial reconciliation system**, I want `SettlementReceipt.NetCents()` to compute net payout using exact integer arithmetic, so that cent values are conserved without floating-point rounding drift.

---

## EARS Requirements

### Requirement 1: Identifier Validation
- **REQ-1.1**: WHEN `Validate()` is called on a `SettlementReceipt` whose `TxID` is empty (`len(TxID) == 0`) or exceeds 128 bytes (`len(TxID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-1.2**: WHEN `Validate()` is called on a `SettlementReceipt` whose `AccountID` is empty (`len(AccountID) == 0`) or exceeds 128 bytes (`len(AccountID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.

### Requirement 2: Monetary Amount and Fee Basis Points Validation
- **REQ-2.1**: WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.2**: WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.3**: WHEN `Validate()` is called on a `SettlementReceipt` where `TxID` has `1 <= len <= 128`, `AccountID` has `1 <= len <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### Requirement 3: Exact Integer Net Cents Computation
- **REQ-3.1**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using `int64` integer arithmetic without any floating-point operations.

### Requirement 4: Strict JSON Decoding and Trailing Token Rejection
- **REQ-4.1**: WHEN `DecodeSettlement(raw []byte)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder` configured with `DisallowUnknownFields()`.
- **REQ-4.2**: WHEN `raw` contains any unknown JSON field not mapped to `tx_id`, `account_id`, `amount_cents`, or `fee_bps`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.3**: WHEN `raw` contains trailing JSON tokens or non-whitespace data after the first JSON object, THE SYSTEM SHALL reject the input and return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.4**: WHEN `raw` is empty, malformed JSON, or fails `Validate()`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.5**: WHEN `raw` is a single valid JSON object with only known fields, no trailing tokens, and passing `Validate()`, THE SYSTEM SHALL return the populated `SettlementReceipt` and `nil` error.

### Requirement 5: Verification Suite
- **REQ-5.1**: WHEN `go test ./settle/...` is executed, THE SYSTEM SHALL run unit tests in `settle/receipt_test.go` covering valid decoding, unknown field rejection, trailing token rejection, boundary validation (`len == 1`, `len == 128`, `len == 129`, `AmountCents == 0`, `FeeBps == 0`, `FeeBps == 10_000`, `FeeBps == 10_001`), and exact `NetCents()` integer arithmetic.

---

## Acceptance Scenarios

#### Scenario: Valid settlement receipt decoding and net calculation
- **GIVEN** raw JSON `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called and `NetCents()` is invoked on the returned `SettlementReceipt`
- **THEN** `DecodeSettlement` returns `SettlementReceipt{TxID: "tx-100", AccountID: "acct-42", AmountCents: 10000, FeeBps: 250}` with `nil` error, and `NetCents()` returns `9750`.

#### Scenario: Unknown JSON field rejected
- **GIVEN** raw JSON `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250,"extra":1}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DecodeSettlement` returns a non-nil `error` due to `DisallowUnknownFields()`.

#### Scenario: Trailing JSON token rejected
- **GIVEN** raw JSON `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}{"tx_id":"tx-101"}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DecodeSettlement` returns a non-nil `error` rejecting the trailing token.

#### Scenario: Trailing whitespace accepted
- **GIVEN** raw JSON `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}  \n`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DecodeSettlement` succeeds with `nil` error.

#### Scenario: Empty or oversized TxID or AccountID rejected
- **GIVEN** a `SettlementReceipt` with `TxID` empty or length `129`, or `AccountID` empty or length `129`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`.

#### Scenario: Boundary valid TxID and AccountID lengths accepted
- **GIVEN** a `SettlementReceipt` with `TxID` length `128`, `AccountID` length `128`, `AmountCents: 1`, and `FeeBps: 0`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns `nil`.

#### Scenario: Invalid AmountCents or FeeBps rejected
- **GIVEN** a `SettlementReceipt` with `AmountCents <= 0` or `FeeBps < 0` or `FeeBps > 10_000`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`.

#### Scenario: Exact integer division in NetCents
- **GIVEN** a `SettlementReceipt` with `AmountCents: 101` and `FeeBps: 333`
- **WHEN** `NetCents()` is called
- **THEN** `(101 * 333) / 10_000` evaluates to `3` via integer division, and `NetCents()` returns `98`.
