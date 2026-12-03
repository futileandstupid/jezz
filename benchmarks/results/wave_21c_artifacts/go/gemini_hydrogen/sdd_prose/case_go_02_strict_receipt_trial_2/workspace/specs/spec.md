# Specification: Settlement Receipt (`settle`)

## Overview

This specification defines the Go package `settle` (targeting Go 1.24+) implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides strict JSON decoding, structural and domain validation, and exact integer-based net settlement calculation for `SettlementReceipt` records.

---

## Public Package, Types, and Signatures

- **Package:** `settle`
- **Files:** `settle/receipt.go`, `settle/receipt_test.go`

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

### US-1: Payment Ingestion Service
As a payment ingestion service, I want to decode raw JSON payloads into `SettlementReceipt` structs while rejecting unknown fields and trailing tokens, so that malformed or unexpected payloads cannot silently corrupt downstream ledger entries.

### US-2: Settlement Validator
As a settlement validator, I want to validate `SettlementReceipt` fields against strict length and numeric bounds, so that empty identifiers, oversized strings, non-positive amounts, or out-of-range fee basis points are rejected with explicit errors.

### US-3: Ledger Accounting Engine
As a ledger accounting engine, I want to compute net settlement cents using exact integer arithmetic without floating-point operations, so that monetary calculations are deterministic and conserve exact integer cents.

---

## EARS Requirements

### Decoding (`DecodeSettlement`)
- **REQ-1:** WHEN `DecodeSettlement(raw []byte)` is called with a JSON payload, THE SYSTEM SHALL decode it using `json.NewDecoder` configured with `DisallowUnknownFields()`.
- **REQ-2:** WHEN the JSON payload contains any field not defined on `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-3:** WHEN the JSON payload is empty, syntactically malformed, or has a mismatched field type, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-4:** WHEN the JSON payload contains any trailing tokens or extra data after the primary JSON object, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-5:** WHEN the decoded `SettlementReceipt` fails `Validate()`, THE SYSTEM SHALL return a non-nil `error` from `DecodeSettlement`.

### Validation (`Validate`)
- **REQ-6:** WHEN `TxID` is empty (`len(TxID) == 0`) or exceeds 128 bytes (`len(TxID) > 128`), THE SYSTEM SHALL return a descriptive non-nil `error` from `Validate()`.
- **REQ-7:** WHEN `AccountID` is empty (`len(AccountID) == 0`) or exceeds 128 bytes (`len(AccountID) > 128`), THE SYSTEM SHALL return a descriptive non-nil `error` from `Validate()`.
- **REQ-8:** WHEN `AmountCents <= 0`, THE SYSTEM SHALL return a descriptive non-nil `error` from `Validate()`.
- **REQ-9:** WHEN `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a descriptive non-nil `error` from `Validate()`.
- **REQ-10:** WHEN all fields satisfy their constraints (`1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, `0 <= FeeBps <= 10_000`), THE SYSTEM SHALL return `nil` from `Validate()`.

### Net Calculation (`NetCents`)
- **REQ-11:** WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exclusively `int64` integer arithmetic (no `float32` or `float64`).

### Testing & Governance
- **REQ-12:** WHEN the test suite in `settle/receipt_test.go` is executed via `go test ./...`, THE SYSTEM SHALL verify all normal flows, boundary values, and error paths without discarding errors via `_`.

---

## Acceptance Scenarios

#### Scenario: Decode valid settlement receipt
- **GIVEN** a valid JSON payload `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns the populated `SettlementReceipt` with `TxID == "tx-100"`, `AccountID == "acct-1"`, `AmountCents == 10000`, `FeeBps == 250`, and a `nil` error.

#### Scenario: Reject unknown JSON field
- **GIVEN** a JSON payload containing an unexpected field `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Reject trailing tokens after JSON object
- **GIVEN** a JSON payload with trailing tokens `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250} {}` or trailing non-whitespace text
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Reject empty or oversized TxID or AccountID
- **GIVEN** a `SettlementReceipt` where `TxID` or `AccountID` is `""` or has length `129`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Accept boundary lengths for TxID and AccountID
- **GIVEN** a `SettlementReceipt` where `TxID` and `AccountID` have length `1` or `128`, `AmountCents == 1`, and `FeeBps == 0` or `FeeBps == 10_000`
- **WHEN** `Validate()` is called
- **THEN** it returns `nil`.

#### Scenario: Reject non-positive AmountCents or out-of-range FeeBps
- **GIVEN** a `SettlementReceipt` with `AmountCents <= 0` or `FeeBps < 0` or `FeeBps > 10_000`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Compute exact integer NetCents
- **GIVEN** a `SettlementReceipt` with `AmountCents = 10005` and `FeeBps = 250`
- **WHEN** `NetCents()` is called
- **THEN** it returns `10005 - (10005 * 250) / 10_000` = `10005 - 250` = `9755` using exact integer division.
