# Specification: Settlement Receipt (`settle`)

## 1. Overview

This specification defines the Go package `settle` (targeting Go 1.24+) implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides strict JSON decoding, domain validation, and exact integer net-amount calculation for financial settlement receipts.

---

## 2. Public API & Data Model

### Package & Files
- **Package**: `settle`
- **Implementation**: `settle/receipt.go`
- **Tests**: `settle/receipt_test.go`

### Type & Function Signatures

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

### US-1: Strict Settlement Decoding
As a **payment ingestion service**, I want to decode raw JSON payloads into `SettlementReceipt` values while rejecting unknown fields and trailing tokens, so that malformed or unexpected payloads never enter the settlement ledger.

### US-2: Receipt Validation
As a **risk and compliance engineer**, I want `SettlementReceipt.Validate()` to enforce identifier bounds, positive monetary amounts, and valid basis-point fee ranges, so that invalid settlement records are caught before processing.

### US-3: Exact Integer Net Settlement Calculation
As a **financial accounting system**, I want `SettlementReceipt.NetCents()` to compute net settlement cents using exact integer arithmetic (`AmountCents - (AmountCents * FeeBps) / 10_000`), so that no floating-point rounding drift occurs.

---

## 4. EARS Requirements

- **REQ-1 (JSON Decoding & Unknown Field Rejection)**: WHEN `DecodeSettlement(raw []byte)` is called with a JSON payload, THE SYSTEM SHALL decode it using `json.NewDecoder` configured with `DisallowUnknownFields()` and return a non-nil `error` if any unknown JSON field is present.
- **REQ-2 (Trailing Token Rejection)**: WHEN `DecodeSettlement(raw []byte)` is called with a payload containing trailing JSON tokens or non-whitespace trailing data after the first JSON object, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-3 (Empty / Malformed JSON Rejection)**: WHEN `DecodeSettlement(raw []byte)` is called with empty bytes, invalid JSON syntax, or a JSON value that cannot unmarshal into `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-4 (Post-Decode Validation)**: WHEN `DecodeSettlement(raw []byte)` successfully decodes a `SettlementReceipt`, THE SYSTEM SHALL invoke `Validate()` and return a non-nil `error` if validation fails.
- **REQ-5 (Identifier Validation)**: WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `TxID` is empty (`len == 0`) or exceeds 128 bytes (`len > 128`), or if `AccountID` is empty (`len == 0`) or exceeds 128 bytes (`len > 128`).
- **REQ-6 (Amount Validation)**: WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `AmountCents <= 0`.
- **REQ-7 (Fee Basis Points Validation)**: WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `FeeBps < 0` or `FeeBps > 10_000`.
- **REQ-8 (Exact Integer Net Calculation)**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using pure `int64` integer arithmetic without floating-point operations.

---

## 5. Acceptance Scenarios

#### Scenario: Decode and validate a well-formed settlement receipt
- **GIVEN** a valid JSON payload `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a `SettlementReceipt` with `TxID == "tx-001"`, `AccountID == "acct-42"`, `AmountCents == 10000`, `FeeBps == 250`, and `err == nil`
- **AND** `receipt.NetCents()` returns `9750` (`10000 - (10000 * 250) / 10000`).

#### Scenario: Reject unknown JSON fields
- **GIVEN** a JSON payload containing an unexpected field `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Reject trailing tokens after valid JSON
- **GIVEN** a payload with trailing JSON or garbage `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} {"extra":1}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Accept trailing whitespace only
- **GIVEN** a valid JSON payload followed only by whitespace `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100}  \n`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it succeeds with `err == nil`.

#### Scenario: Reject invalid TxID or AccountID
- **GIVEN** a `SettlementReceipt` where `TxID` is `""` or has length `129`, OR `AccountID` is `""` or has length `129`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Accept boundary identifier lengths
- **GIVEN** a `SettlementReceipt` where `TxID` and `AccountID` each have length `1` or `128`, `AmountCents == 1`, and `FeeBps == 0`
- **WHEN** `Validate()` is called
- **THEN** it returns `nil`.

#### Scenario: Reject non-positive AmountCents
- **GIVEN** a `SettlementReceipt` with `AmountCents == 0` or `AmountCents == -100`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Reject out-of-range FeeBps
- **GIVEN** a `SettlementReceipt` with `FeeBps == -1` or `FeeBps == 10001`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Exact integer truncation in NetCents
- **GIVEN** a `SettlementReceipt` with `AmountCents == 1001` and `FeeBps == 333` (`1001 * 333 / 10000 == 33` via integer division)
- **WHEN** `NetCents()` is called
- **THEN** it returns `968` (`1001 - 33`), matching `AmountCents - (AmountCents * FeeBps) / 10_000`.

#### Scenario: Zero and full fee basis points boundaries
- **GIVEN** a `SettlementReceipt` with `AmountCents == 5000` and `FeeBps == 0`
- **WHEN** `NetCents()` is called
- **THEN** it returns `5000`
- **AND GIVEN** `FeeBps == 10000`
- **WHEN** `NetCents()` is called
- **THEN** it returns `0`.
