# Specification: `settle` Package

## Overview

Target runtime: Go 1.24+
Package path: `settle`
Deliverables:
- `settle/receipt.go`
- `settle/receipt_test.go`

This specification defines the `settle` package for decoding, validating, and computing exact integer net settlement amounts for `SettlementReceipt` payloads.

---

## Public API Signatures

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

## User Stories

### US-1: Strict Settlement Decoding
As a settlement service engineer, I want to decode raw JSON bytes into a `SettlementReceipt` using strict field and token validation, so that unknown fields, malformed JSON, or trailing tokens are rejected before processing.

### US-2: Receipt Field Validation
As a financial systems operator, I want every `SettlementReceipt` to validate transaction and account identifiers, positive cent amounts, and bounded basis-point fees, so that invalid or out-of-range settlement records fail fast with explicit errors.

### US-3: Exact Integer Net Calculation
As a ledger accounting engineer, I want net settlement cents computed strictly with `int64` integer arithmetic (`AmountCents - (AmountCents * FeeBps) / 10_000`), so that no floating-point precision loss occurs.

---

## EARS Requirements

- **REQ-1 (JSON Decoding & Unknown Field Rejection):** WHEN `DecodeSettlement(raw []byte)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder` configured with `DisallowUnknownFields()` and return a non-nil `error` if any unknown JSON field or syntax error is present.
- **REQ-2 (Trailing Token Rejection):** WHEN `DecodeSettlement(raw []byte)` finishes decoding a `SettlementReceipt` value, THE SYSTEM SHALL check for any trailing JSON tokens or non-whitespace trailing data and return a non-nil `error` if the stream does not reach `io.EOF`.
- **REQ-3 (Post-Decode Validation):** WHEN `DecodeSettlement(raw []byte)` successfully decodes a single JSON object into `SettlementReceipt`, THE SYSTEM SHALL invoke `Validate()` and return its `error` if validation fails.
- **REQ-4 (Identifier Validation):** WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `TxID` is empty (`len(TxID) == 0`) or exceeds 128 bytes/characters (`len(TxID) > 128`), or if `AccountID` is empty (`len(AccountID) == 0`) or exceeds 128 bytes/characters (`len(AccountID) > 128`).
- **REQ-5 (Amount Validation):** WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `AmountCents <= 0`.
- **REQ-6 (Fee Basis Points Validation):** WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return a non-nil `error` if `FeeBps < 0` or `FeeBps > 10_000`.
- **REQ-7 (Exact Net Cents Computation):** WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exact `int64` integer arithmetic without floating-point operations.
- **REQ-8 (Test Suite Coverage):** WHEN `go test ./settle/...` is executed, THE SYSTEM SHALL verify all valid flows, boundary conditions, validation failures, unknown JSON fields, malformed JSON, trailing tokens, and exact integer arithmetic in `settle/receipt_test.go`.

---

## Acceptance Scenarios

#### Scenario: Decode and validate a valid settlement receipt
- **GIVEN** a JSON payload `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a `SettlementReceipt` with `TxID: "tx-001"`, `AccountID: "acct-42"`, `AmountCents: 10000`, `FeeBps: 250`, and a `nil` error
- **AND** `NetCents()` returns `9750` (`10000 - (10000 * 250) / 10_000`).

#### Scenario: Reject unknown JSON fields
- **GIVEN** a JSON payload containing an unexpected field such as `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100,"extra":"bad"}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a non-nil `error` due to `DisallowUnknownFields()`.

#### Scenario: Reject trailing JSON tokens
- **GIVEN** a JSON payload with trailing tokens such as `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} {}` or trailing non-whitespace bytes
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Reject empty or oversized TxID or AccountID
- **GIVEN** a `SettlementReceipt` where `TxID` is `""` or has length `129`, OR `AccountID` is `""` or has length `129`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Accept boundary lengths for TxID and AccountID
- **GIVEN** a `SettlementReceipt` with `TxID` of length `128`, `AccountID` of length `128`, `AmountCents: 1`, and `FeeBps: 0`
- **WHEN** `Validate()` is called
- **THEN** it returns `nil`.

#### Scenario: Reject non-positive AmountCents
- **GIVEN** a `SettlementReceipt` with `AmountCents <= 0` (e.g., `0` or `-100`)
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Reject out-of-range FeeBps
- **GIVEN** a `SettlementReceipt` with `FeeBps < 0` (e.g., `-1`) or `FeeBps > 10_000` (e.g., `10001`)
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil `error`.

#### Scenario: Exact integer truncation in NetCents
- **GIVEN** a `SettlementReceipt` with `AmountCents: 101` and `FeeBps: 250`
- **WHEN** `NetCents()` is called
- **THEN** `(101 * 250) / 10_000` evaluates to `2` via integer division, and `NetCents()` returns `99`.

#### Scenario: Boundary FeeBps values in NetCents
- **GIVEN** a `SettlementReceipt` with `AmountCents: 5000` and `FeeBps: 0` or `FeeBps: 10_000`
- **WHEN** `NetCents()` is called
- **THEN** it returns `5000` when `FeeBps == 0` and `0` when `FeeBps == 10_000`.
