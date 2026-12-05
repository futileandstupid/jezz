# Specification: `settle` Package — Settlement Receipt Decoding, Validation, and Net Calculation

## 1. Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` and verified by `settle/receipt_test.go`. The package provides strict JSON decoding, domain validation, and exact integer net-cent calculation for settlement receipts without floating-point arithmetic or discarded errors.

## 2. Public API & File Layout

### Target Files
- `settle/receipt.go`
- `settle/receipt_test.go`

### Exact Package, Type, and Function Signatures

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

### US-1: Strict Settlement Receipt Decoding
As a settlement pipeline engineer, I want to decode raw JSON byte payloads into a `SettlementReceipt` using strict field and token checking, so that unknown fields, malformed payloads, and trailing garbage tokens are rejected before entering the ledger.

### US-2: Domain Validation of Settlement Fields
As a financial risk engineer, I want to validate transaction identifiers, settlement amounts, and fee basis points on a `SettlementReceipt`, so that empty or oversized identifiers, non-positive amounts, and out-of-range fees are caught with explicit descriptive errors.

### US-3: Exact Integer Net Settlement Calculation
As a treasury accountant, I want to compute the net settlement amount in integer cents from `AmountCents` and `FeeBps`, so that monetary calculations never suffer from floating-point rounding drift and cents are conserved deterministically.

## 4. EARS Requirements

### REQ-1: Struct Schema and JSON Mapping
- THE SYSTEM SHALL define `SettlementReceipt` in package `settle` (`settle/receipt.go`) with exported fields `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

### REQ-2: Receipt Validation (`Validate() error`)
- WHEN `Validate()` is called with `TxID` empty (`len(r.TxID) == 0`) or exceeding 128 bytes (`len(r.TxID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- WHEN `Validate()` is called with `AccountID` empty (`len(r.AccountID) == 0`) or exceeding 128 bytes (`len(r.AccountID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- WHEN `Validate()` is called with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- WHEN `Validate()` is called with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- WHEN `Validate()` is called on a `SettlementReceipt` where `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### REQ-3: Exact Integer Net Calculation (`NetCents() int64`)
- WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` using exclusively `int64` integer arithmetic without any floating-point operations.
- WHEN `FeeBps` is `0`, THE SYSTEM SHALL return `r.AmountCents`.
- WHEN `FeeBps` is `10_000`, THE SYSTEM SHALL return `0`.

### REQ-4: Strict JSON Decoding (`DecodeSettlement(raw []byte) (SettlementReceipt, error)`)
- WHEN `DecodeSettlement(raw)` is called, THE SYSTEM SHALL initialize a `json.NewDecoder` over `raw` and enable `DisallowUnknownFields()`.
- WHEN `raw` contains any JSON field not declared on `SettlementReceipt`, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- WHEN `raw` contains malformed JSON or is empty, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- WHEN `raw` contains any trailing JSON token or non-whitespace data after the first JSON object, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- WHEN `raw` decodes into a `SettlementReceipt` that fails `Validate()`, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and the validation `error`.
- WHEN `raw` contains a single valid JSON object with only known fields, no trailing tokens, and passing `Validate()`, THE SYSTEM SHALL return the populated `SettlementReceipt` and a `nil` error.

### REQ-5: Error Handling & Test Verification
- THE SYSTEM SHALL target Go 1.24+ and propagate all errors explicitly without discarding errors via `_`.
- THE SYSTEM SHALL include comprehensive unit tests in `settle/receipt_test.go` covering all normal flows, boundary conditions, validation failures, integer arithmetic cases, unknown fields, and trailing tokens.

## 5. Acceptance Scenarios

#### Scenario: Decode and validate a well-formed settlement receipt
- GIVEN a JSON payload `{"tx_id":"tx-1001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a `SettlementReceipt` with `TxID == "tx-1001"`, `AccountID == "acct-42"`, `AmountCents == 10000`, `FeeBps == 250`, and a `nil` error
- AND `NetCents()` returns `9750`.

#### Scenario: Reject unknown JSON fields
- GIVEN a JSON payload `{"tx_id":"tx-1001","account_id":"acct-42","amount_cents":10000,"fee_bps":250,"extra":true}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a zero-value `SettlementReceipt` and a non-nil error indicating an unknown field.

#### Scenario: Reject trailing JSON tokens
- GIVEN a JSON payload `{"tx_id":"tx-1001","account_id":"acct-42","amount_cents":10000,"fee_bps":250} {"tx_id":"tx-1002"}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a zero-value `SettlementReceipt` and a non-nil error rejecting trailing tokens.

#### Scenario: Reject trailing non-JSON garbage after valid object
- GIVEN a JSON payload `{"tx_id":"tx-1001","account_id":"acct-42","amount_cents":10000,"fee_bps":250} trailing`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a zero-value `SettlementReceipt` and a non-nil error.

#### Scenario: Reject empty or oversized TxID and AccountID
- GIVEN a `SettlementReceipt` with empty `TxID`, or `len(TxID) == 129`, or empty `AccountID`, or `len(AccountID) == 129`
- WHEN `Validate()` is called
- THEN it returns a non-nil descriptive error.

#### Scenario: Accept boundary lengths for TxID and AccountID
- GIVEN a `SettlementReceipt` with `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, and `FeeBps == 0`
- WHEN `Validate()` is called
- THEN it returns `nil`.

#### Scenario: Reject non-positive AmountCents
- GIVEN a `SettlementReceipt` with `AmountCents == 0` or `AmountCents == -500`
- WHEN `Validate()` is called
- THEN it returns a non-nil descriptive error.

#### Scenario: Reject out-of-range FeeBps
- GIVEN a `SettlementReceipt` with `FeeBps == -1` or `FeeBps == 10001`
- WHEN `Validate()` is called
- THEN it returns a non-nil descriptive error.

#### Scenario: Compute exact integer NetCents with truncation and boundary fees
- GIVEN a `SettlementReceipt` with `AmountCents == 1001` and `FeeBps == 333`
- WHEN `NetCents()` is called
- THEN it returns `1001 - (1001 * 333) / 10000` which equals `968` using exact integer division
- AND when `FeeBps == 0`, `NetCents()` returns `AmountCents`
- AND when `FeeBps == 10000`, `NetCents()` returns `0`.
