# Specification: Settlement Receipt Package (`settle`)

## Overview

This specification defines the `settle` Go package (targeting Go 1.24+) located in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides deterministic, integer-exact settlement receipt modeling, validation, net amount calculation, and strict JSON decoding.

## Package & Public API Signatures

- **Package**: `settle`
- **Implementation File**: `settle/receipt.go`
- **Test File**: `settle/receipt_test.go`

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

1. **Settlement Engineer — Strict Receipt Validation**
   - As a settlement engineer, I want `SettlementReceipt.Validate()` to enforce identifier bounds, positive monetary amounts, and valid basis-point fee ranges, so that malformed or out-of-bounds settlement records are rejected before ledger posting.

2. **Financial Systems Architect — Exact Integer Net Calculation**
   - As a financial systems architect, I want `SettlementReceipt.NetCents()` to compute the net settlement amount using exact 64-bit integer arithmetic without floating-point operations, so that cent-level precision is strictly preserved.

3. **API Security Engineer — Strict JSON Decoding**
   - As an API security engineer, I want `DecodeSettlement(raw []byte)` to reject unknown JSON fields, malformed payloads, and trailing tokens, so that unexpected or smuggled input cannot bypass validation.

---

## EARS Requirements

### R1: Receipt Validation (`Validate`)
- **R1.1**: WHEN `Validate()` is called on a `SettlementReceipt` with an empty `TxID` (`len(TxID) == 0`) or `len(TxID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **R1.2**: WHEN `Validate()` is called on a `SettlementReceipt` with an empty `AccountID` (`len(AccountID) == 0`) or `len(AccountID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **R1.3**: WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **R1.4**: WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **R1.5**: WHEN `Validate()` is called on a `SettlementReceipt` where `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### R2: Exact Net Cents Calculation (`NetCents`)
- **R2.1**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exact integer arithmetic (`int64`) with zero floating-point operations.

### R3: Strict JSON Decoding (`DecodeSettlement`)
- **R3.1**: WHEN `DecodeSettlement(raw)` is called with valid JSON matching `SettlementReceipt` fields and no trailing tokens, THE SYSTEM SHALL decode the payload using `json.NewDecoder` with `DisallowUnknownFields()`, validate the resulting receipt via `Validate()`, and return `(receipt, nil)`.
- **R3.2**: WHEN `DecodeSettlement(raw)` receives JSON containing any unknown field, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **R3.3**: WHEN `DecodeSettlement(raw)` receives empty input, malformed JSON, or JSON followed by any trailing token (other than whitespace), THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **R3.4**: WHEN `DecodeSettlement(raw)` decodes a syntactically valid JSON object whose field values fail `Validate()`, THE SYSTEM SHALL return a zero `SettlementReceipt` and the non-nil validation `error`.

---

## Acceptance Scenarios

#### Scenario: Valid settlement receipt passes validation and computes exact net cents
- **GIVEN** a `SettlementReceipt` with `TxID: "tx-001"`, `AccountID: "acct-42"`, `AmountCents: 10000`, and `FeeBps: 250`
- **WHEN** `Validate()` and `NetCents()` are called
- **THEN** `Validate()` returns `nil` and `NetCents()` returns `9750` (`10000 - (10000 * 250) / 10000`)

#### Scenario: Integer division truncates fractional fee cents deterministically
- **GIVEN** a `SettlementReceipt` with `TxID: "tx-002"`, `AccountID: "acct-42"`, `AmountCents: 105`, and `FeeBps: 150`
- **WHEN** `NetCents()` is called
- **THEN** `(105 * 150) / 10000` evaluates to `1` in integer arithmetic and `NetCents()` returns `104`

#### Scenario: Boundary values for identifiers, amount, and fee basis points
- **GIVEN** a `SettlementReceipt` with 128-character `TxID`, 128-character `AccountID`, `AmountCents: 1`, and `FeeBps: 0` or `FeeBps: 10000`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns `nil`, and `NetCents()` returns `1` for `FeeBps: 0` and `0` for `FeeBps: 10000`

#### Scenario: Invalid identifier lengths fail validation
- **GIVEN** a `SettlementReceipt` with an empty `TxID`, a 129-character `TxID`, an empty `AccountID`, or a 129-character `AccountID`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`

#### Scenario: Non-positive amount or out-of-range fee fails validation
- **GIVEN** a `SettlementReceipt` with `AmountCents <= 0`, `FeeBps < 0`, or `FeeBps > 10000`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`

#### Scenario: DecodeSettlement succeeds on valid JSON with optional surrounding whitespace
- **GIVEN** a `raw` byte slice containing `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":5000,"fee_bps":100}` with trailing whitespace
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns the populated `SettlementReceipt` and `nil` error

#### Scenario: DecodeSettlement rejects unknown JSON fields
- **GIVEN** a `raw` byte slice containing `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":5000,"fee_bps":100,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`

#### Scenario: DecodeSettlement rejects trailing JSON tokens
- **GIVEN** a `raw` byte slice containing `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":5000,"fee_bps":100}{}` or trailing scalar tokens
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`

#### Scenario: DecodeSettlement rejects malformed JSON or invalid field values
- **GIVEN** a `raw` byte slice with invalid JSON syntax, empty input, or `amount_cents: 0`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`
