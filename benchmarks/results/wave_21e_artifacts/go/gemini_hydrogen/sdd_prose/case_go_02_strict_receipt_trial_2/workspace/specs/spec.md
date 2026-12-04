# Specification: Settlement Receipt (`settle`)

## Overview
This specification defines the Go package `settle` (targeting Go 1.24+) implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides strict JSON decoding, domain validation, and exact integer-based net settlement calculation for `SettlementReceipt` records.

## Exact Public Signatures

Package: `settle`
Files: `settle/receipt.go`, `settle/receipt_test.go`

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

- **US-1 (Ledger Ingestion):** As a payment settlement engineer, I want to decode raw JSON payloads into a `SettlementReceipt` using strict field checking and trailing-token rejection, so that malformed or unexpected payloads never enter the settlement ledger.
- **US-2 (Domain Validation):** As a risk and compliance engineer, I want `SettlementReceipt.Validate()` to enforce bounded identifiers, positive monetary amounts, and valid basis-point fee ranges, so that invalid receipts are rejected with explicit errors.
- **US-3 (Exact Financial Arithmetic):** As a financial systems auditor, I want `SettlementReceipt.NetCents()` to compute net settlement cents using exact `int64` arithmetic without floating-point operations, so that cent totals are strictly conserved.

## EARS Requirements

- **REQ-1 (Strict JSON Decoding):** WHEN `DecodeSettlement(raw []byte)` is called with a JSON byte slice, THE SYSTEM SHALL decode it using `json.NewDecoder` configured with `DisallowUnknownFields()`, rejecting any unknown JSON fields.
- **REQ-2 (Trailing Token Rejection):** WHEN `DecodeSettlement(raw []byte)` decodes a primary JSON value and additional non-whitespace tokens follow it in `raw`, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-3 (Empty or Malformed JSON Rejection):** WHEN `DecodeSettlement(raw []byte)` receives empty input, invalid JSON syntax, or type-mismatched fields, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-4 (Identifier Validation):** WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `TxID` is empty or `len(TxID) > 128`, or if `AccountID` is empty or `len(AccountID) > 128`.
- **REQ-5 (Amount Validation):** WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `AmountCents <= 0`.
- **REQ-6 (Fee Basis Points Validation):** WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `FeeBps < 0` or `FeeBps > 10_000`.
- **REQ-7 (Valid Receipt Acceptance):** WHEN `Validate()` is called on a `SettlementReceipt` with non-empty `TxID` (`len <= 128`), non-empty `AccountID` (`len <= 128`), `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.
- **REQ-8 (Exact Integer Net Calculation):** WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return `AmountCents - (AmountCents * FeeBps) / 10_000` using exact `int64` integer arithmetic without any floating-point conversion.
- **REQ-9 (Explicit Error Handling):** WHEN any decoding, trailing-token check, or validation step produces an error, THE SYSTEM SHALL return an explicit `error` value and never discard errors via `_`.

## Acceptance Scenarios

#### Scenario: Decode and validate a valid settlement receipt
- **GIVEN** a valid JSON payload `{"tx_id":"tx_001","account_id":"acct_123","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` and `receipt.Validate()` are called
- **THEN** `DecodeSettlement` returns the populated `SettlementReceipt` and a `nil` error, `Validate()` returns `nil`, and `NetCents()` returns `9750`.

#### Scenario: Reject unknown JSON fields
- **GIVEN** a JSON payload containing an unexpected field `{"tx_id":"tx_001","account_id":"acct_123","amount_cents":1000,"fee_bps":100,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DecodeSettlement` returns a non-nil `error` because `DisallowUnknownFields()` is enabled.

#### Scenario: Reject trailing tokens after JSON object
- **GIVEN** a byte slice containing a valid JSON object followed by trailing data `{"tx_id":"tx_001","account_id":"acct_123","amount_cents":1000,"fee_bps":100} {"extra":1}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DecodeSettlement` returns a non-nil `error` rejecting the trailing token.

#### Scenario: Reject invalid TxID or AccountID lengths
- **GIVEN** a `SettlementReceipt` where `TxID` is `""` or has `len > 128`, or `AccountID` is `""` or has `len > 128`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`.

#### Scenario: Reject non-positive AmountCents and out-of-range FeeBps
- **GIVEN** a `SettlementReceipt` with `AmountCents <= 0`, `FeeBps < 0`, or `FeeBps > 10_000`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`.

#### Scenario: Exact integer division truncation in NetCents
- **GIVEN** a `SettlementReceipt` with `AmountCents = 1001` and `FeeBps = 250`
- **WHEN** `NetCents()` is called
- **THEN** `NetCents()` computes `1001 - (1001 * 250) / 10_000 = 1001 - 25 = 976` using integer division.

#### Scenario: Boundary values for FeeBps and identifier lengths
- **GIVEN** a `SettlementReceipt` with 128-byte `TxID` and `AccountID`, `AmountCents = 1`, and `FeeBps = 0` or `FeeBps = 10_000`
- **WHEN** `Validate()` and `NetCents()` are called
- **THEN** `Validate()` returns `nil`, `NetCents()` returns `1` for `FeeBps = 0`, and `NetCents()` returns `0` for `FeeBps = 10_000`.
