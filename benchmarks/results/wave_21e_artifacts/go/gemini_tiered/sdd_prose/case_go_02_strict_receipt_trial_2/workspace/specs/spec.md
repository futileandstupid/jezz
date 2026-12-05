# Specification: Settlement Receipt (`settle`)

## 1. Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package models monetary settlement receipts, enforces strict input validation, computes exact integer net settlement amounts in cents without floating-point arithmetic, and decodes JSON payloads strictly by rejecting unknown fields and trailing tokens.

## 2. Public API Signatures

All exact package paths, file locations, type names, field names, struct tags, and function/method signatures MUST be preserved:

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

## 3. User Stories

### US-1: Strict Settlement Receipt Validation
As a **payment ledger engineer**, I want to validate `SettlementReceipt` fields before recording a settlement, so that empty or oversized identifiers, non-positive amounts, and out-of-range fee rates are rejected with descriptive errors.

### US-2: Exact Integer Net Settlement Calculation
As a **financial reconciliation engineer**, I want to calculate net settlement cents using exact `int64` integer arithmetic, so that floating-point rounding drift never corrupts cent-level accounting.

### US-3: Hardened JSON Decoding
As a **platform security engineer**, I want to decode settlement JSON payloads using `json.NewDecoder` with `DisallowUnknownFields()` and trailing-token rejection, so that malformed payloads, unexpected fields, or smuggled extra JSON objects are rejected before processing.

## 4. Functional Requirements (EARS)

### Validation (`Validate`)
- **REQ-VAL-01**: WHEN `Validate()` is called on a `SettlementReceipt` with an empty `TxID` (`len(TxID) == 0`) or `len(TxID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-02**: WHEN `Validate()` is called on a `SettlementReceipt` with an empty `AccountID` (`len(AccountID) == 0`) or `len(AccountID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-03**: WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-04**: WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-05**: WHEN `Validate()` is called on a `SettlementReceipt` where `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### Net Settlement Arithmetic (`NetCents`)
- **REQ-NET-01**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exact `int64` integer arithmetic with no floating-point operations.
- **REQ-NET-02**: WHEN `FeeBps` is `0`, THE SYSTEM SHALL return `AmountCents` unchanged.
- **REQ-NET-03**: WHEN `FeeBps` is `10_000` (100%), THE SYSTEM SHALL return `0`.

### Strict JSON Decoding (`DecodeSettlement`)
- **REQ-DEC-01**: WHEN `DecodeSettlement(raw []byte)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder(bytes.NewReader(raw))` configured with `DisallowUnknownFields()`.
- **REQ-DEC-02**: WHEN `raw` contains any JSON field not defined on `SettlementReceipt`, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- **REQ-DEC-03**: WHEN `raw` contains invalid JSON syntax or is empty, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- **REQ-DEC-04**: WHEN `raw` contains trailing tokens after the first JSON object (such as a second JSON object, literal, or garbage bytes beyond whitespace), THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- **REQ-DEC-05**: WHEN `raw` decodes into a `SettlementReceipt` with no trailing tokens, THE SYSTEM SHALL invoke `Validate()` and return a zero-value `SettlementReceipt` and the validation `error` if validation fails.
- **REQ-DEC-06**: WHEN `raw` contains a single valid JSON object whose fields satisfy `Validate()` (with optional surrounding whitespace), THE SYSTEM SHALL return the populated `SettlementReceipt` and a `nil` error.

### Engineering & Quality Constraints
- **REQ-ENG-01**: THE SYSTEM SHALL target Go 1.24+ and return explicit `error` values without discarding errors via `_`.
- **REQ-ENG-02**: THE SYSTEM SHALL include comprehensive unit tests in `settle/receipt_test.go` covering normal flows, boundary values, unknown fields, trailing tokens, malformed JSON, and exact integer fee calculations.

## 5. Acceptance Scenarios

#### Scenario: Valid receipt passes validation
- **GIVEN** a `SettlementReceipt` with `TxID: "tx_001"`, `AccountID: "acct_123"`, `AmountCents: 10000`, and `FeeBps: 250`
- **WHEN** `Validate()` is called
- **THEN** it returns `nil`

#### Scenario: Boundary identifier lengths and fee rates pass validation
- **GIVEN** a `SettlementReceipt` with 128-character `TxID`, 128-character `AccountID`, `AmountCents: 1`, and `FeeBps: 0` (or `FeeBps: 10_000`)
- **WHEN** `Validate()` is called
- **THEN** it returns `nil`

#### Scenario: Empty or oversized TxID fails validation
- **GIVEN** a `SettlementReceipt` with `TxID` set to `""` or a 129-character string, and valid `AccountID`, `AmountCents`, and `FeeBps`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`

#### Scenario: Empty or oversized AccountID fails validation
- **GIVEN** a `SettlementReceipt` with `AccountID` set to `""` or a 129-character string, and valid `TxID`, `AmountCents`, and `FeeBps`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`

#### Scenario: Non-positive AmountCents fails validation
- **GIVEN** a `SettlementReceipt` with `AmountCents` set to `0` or `-500`, and valid `TxID`, `AccountID`, and `FeeBps`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`

#### Scenario: Out-of-range FeeBps fails validation
- **GIVEN** a `SettlementReceipt` with `FeeBps` set to `-1` or `10_001`, and valid `TxID`, `AccountID`, and `AmountCents`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`

#### Scenario: NetCents computes exact integer net amount
- **GIVEN** a `SettlementReceipt` with `AmountCents: 10000` and `FeeBps: 250`
- **WHEN** `NetCents()` is called
- **THEN** it returns `9750` (`10000 - (10000 * 250) / 10_000`)

#### Scenario: NetCents truncates fractional fee cents toward zero via integer division
- **GIVEN** a `SettlementReceipt` with `AmountCents: 101` and `FeeBps: 333`
- **WHEN** `NetCents()` is called
- **THEN** it returns `98` (`101 - (101 * 333) / 10_000` where `(33633) / 10_000 == 3`)

#### Scenario: DecodeSettlement decodes a valid JSON payload with trailing whitespace
- **GIVEN** raw JSON bytes `{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":100}   \n`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns the matching `SettlementReceipt` and a `nil` error

#### Scenario: DecodeSettlement rejects unknown JSON fields
- **GIVEN** raw JSON bytes `{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":100,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero-value `SettlementReceipt` and a non-nil `error`

#### Scenario: DecodeSettlement rejects trailing JSON tokens
- **GIVEN** raw JSON bytes `{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":100} {"tx_id":"tx_2"}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero-value `SettlementReceipt` and a non-nil `error`

#### Scenario: DecodeSettlement rejects malformed JSON or empty input
- **GIVEN** raw bytes `{"tx_id":"tx_1"` or empty bytes `[]byte{}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero-value `SettlementReceipt` and a non-nil `error`

#### Scenario: DecodeSettlement enforces Validate on decoded struct
- **GIVEN** raw JSON bytes `{"tx_id":"tx_1","account_id":"acct_1","amount_cents":0,"fee_bps":100}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero-value `SettlementReceipt` and a non-nil validation `error`
