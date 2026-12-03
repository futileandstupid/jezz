# Specification: `settle` Settlement Receipt Package

## Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides strict JSON decoding, domain validation, and exact integer net-amount calculation for settlement receipts.

## Exact Public API & File Layout

- **Target Runtime**: Go 1.24+
- **Files**:
  - `settle/receipt.go`
  - `settle/receipt_test.go`
- **Package**: `package settle`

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

## User Stories

### US-1: Strict Settlement Decoding
As a settlement ingestion service, I want to decode raw JSON payloads into a `SettlementReceipt` while rejecting unknown fields and trailing tokens, so that malformed or unexpected payloads never enter the ledger pipeline.

### US-2: Settlement Receipt Validation
As a financial clearing engineer, I want `SettlementReceipt.Validate()` to enforce identifier length bounds, positive cent amounts, and valid basis-point fee ranges, so that invalid settlement records are caught with descriptive errors before processing.

### US-3: Exact Integer Net Settlement Calculation
As a treasury accountant, I want `SettlementReceipt.NetCents()` to compute net settlement cents using exact `int64` arithmetic without floating-point operations, so that monetary cent totals are deterministic and strictly conserved.

## Functional Requirements (EARS)

### REQ-1: Data Model
- **REQ-1.1**: THE SYSTEM SHALL define `SettlementReceipt` in package `settle` (`settle/receipt.go`) with exact exported fields and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

### REQ-2: Validation (`Validate() error`)
- **REQ-2.1**: WHEN `Validate()` is called with an empty `TxID` (`len(TxID) == 0`) or `len(TxID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.2**: WHEN `Validate()` is called with an empty `AccountID` (`len(AccountID) == 0`) or `len(AccountID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.3**: WHEN `Validate()` is called with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.4**: WHEN `Validate()` is called with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.5**: WHEN `Validate()` is called with `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### REQ-3: Exact Integer Net Calculation (`NetCents() int64`)
- **REQ-3.1**: THE SYSTEM SHALL compute `NetCents()` using exact `int64` integer arithmetic as `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` without using floating-point types (`float32` or `float64`).
- **REQ-3.2**: WHEN `FeeBps == 0`, THE SYSTEM SHALL return `AmountCents`.
- **REQ-3.3**: WHEN `FeeBps == 10_000`, THE SYSTEM SHALL return `0`.

### REQ-4: Strict JSON Decoding (`DecodeSettlement(raw []byte) (SettlementReceipt, error)`)
- **REQ-4.1**: THE SYSTEM SHALL decode `raw` using `encoding/json.NewDecoder` configured with `DisallowUnknownFields()`.
- **REQ-4.2**: WHEN `raw` contains any JSON field not declared on `SettlementReceipt`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.3**: WHEN `raw` contains trailing JSON tokens or non-whitespace trailing data after the first JSON object, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.4**: WHEN `raw` is empty, malformed JSON, or contains wrong JSON value types, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.5**: WHEN JSON decoding succeeds without trailing tokens, THE SYSTEM SHALL invoke `Validate()` on the decoded receipt; IF validation fails, THE SYSTEM SHALL return a zero `SettlementReceipt` and the validation `error`.
- **REQ-4.6**: THE SYSTEM SHALL handle all errors explicitly without discarding any returned `error` via `_`.

### REQ-5: Verification
- **REQ-5.1**: THE SYSTEM SHALL provide comprehensive Go unit tests in `settle/receipt_test.go` covering valid decoding, unknown fields, trailing tokens, malformed JSON, boundary validation checks, and exact integer `NetCents()` calculations.

## Acceptance Scenarios

#### Scenario: Decode and validate a well-formed settlement receipt
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a `SettlementReceipt{TxID: "tx-001", AccountID: "acct-42", AmountCents: 10000, FeeBps: 250}` and a `nil` error
- **AND** calling `NetCents()` returns `9750`.

#### Scenario: Reject unknown JSON field
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero `SettlementReceipt` and a non-nil error rejecting the unknown field.

#### Scenario: Reject trailing JSON tokens
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250} {"tx_id":"tx-002"}`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero `SettlementReceipt` and a non-nil error indicating trailing data.

#### Scenario: Allow harmless trailing whitespace
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":0}   \n\t`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns the decoded `SettlementReceipt` and a `nil` error.

#### Scenario: Reject invalid TxID and AccountID lengths
- **GIVEN** a `SettlementReceipt` with `TxID` empty or length 129, OR `AccountID` empty or length 129
- **WHEN** `Validate()` is invoked
- **THEN** it returns a non-nil descriptive error.

#### Scenario: Accept boundary TxID and AccountID lengths of 128
- **GIVEN** a `SettlementReceipt` with `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, and `FeeBps == 0`
- **WHEN** `Validate()` is invoked
- **THEN** it returns `nil`.

#### Scenario: Reject non-positive AmountCents
- **GIVEN** a `SettlementReceipt` with `AmountCents == 0` or `AmountCents == -100`
- **WHEN** `Validate()` is invoked
- **THEN** it returns a non-nil descriptive error.

#### Scenario: Reject out-of-range FeeBps
- **GIVEN** a `SettlementReceipt` with `FeeBps == -1` or `FeeBps == 10001`
- **WHEN** `Validate()` is invoked
- **THEN** it returns a non-nil descriptive error.

#### Scenario: Exact integer NetCents calculation with truncation and bounds
- **GIVEN** a `SettlementReceipt` with `AmountCents: 1001` and `FeeBps: 333`
- **WHEN** `NetCents()` is invoked
- **THEN** `(1001 * 333) / 10000 == 33` using integer division, and `NetCents()` returns `968`
- **AND** when `FeeBps == 0`, `NetCents()` returns `1001`
- **AND** when `FeeBps == 10000`, `NetCents()` returns `0`.
