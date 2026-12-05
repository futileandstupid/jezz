# Specification: Go Package `settle` (`SettlementReceipt`)

## 1. Overview

This specification defines the Go `settle` package (targeting Go 1.24+) located in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package models settlement receipts, enforces strict input and JSON decoding validation, and computes exact net settlement amounts using integer arithmetic.

## 2. Public Package, Type, and Function Signatures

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

## 3. Persona User Stories

1. **Settlement Engineer**
   - As a Settlement Engineer, I want a strongly typed `SettlementReceipt` struct with strict field validation (`Validate() error`), so that invalid transaction IDs, account IDs, amounts, or fee basis points are rejected before ledger posting.
2. **Payments Platform Developer**
   - As a Payments Platform Developer, I want `NetCents() int64` to calculate net settlement amounts using exact integer arithmetic (`AmountCents - (AmountCents * FeeBps) / 10_000`), so that monetary calculations never suffer from floating-point rounding errors.
3. **Security & API Integrator**
   - As a Security & API Integrator, I want `DecodeSettlement(raw []byte) (SettlementReceipt, error)` to decode JSON using `json.NewDecoder` with `DisallowUnknownFields()`, reject trailing JSON tokens, and run `Validate()`, so that malformed, unexpected, or smuggled payloads are blocked at the ingestion boundary.

## 4. EARS Requirements

- **REQ-1 (Identifier Validation):** WHEN `Validate()` is called on a `SettlementReceipt` with an empty `TxID`, an empty `AccountID`, `len(TxID) > 128`, or `len(AccountID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2 (Amount Validation):** WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-3 (Fee Basis Points Validation):** WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-4 (Valid Receipt Acceptance):** WHEN `Validate()` is called on a `SettlementReceipt` with `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.
- **REQ-5 (Exact Integer Net Calculation):** WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exact `int64` integer arithmetic without floating-point operations.
- **REQ-6 (Strict JSON Decoding):** WHEN `DecodeSettlement(raw []byte)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder(bytes.NewReader(raw))` configured with `DisallowUnknownFields()`.
- **REQ-7 (Trailing Token Rejection):** WHEN `DecodeSettlement(raw []byte)` decodes a primary JSON value and encounters any trailing tokens or non-EOF data after the first JSON value, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-8 (Post-Decode Validation):** WHEN `DecodeSettlement(raw []byte)` successfully decodes a single JSON object into `SettlementReceipt`, THE SYSTEM SHALL invoke `Validate()` on the decoded receipt and return any validation error without discarding errors via `_`.

## 5. Acceptance Scenarios

#### Scenario: Valid settlement receipt decoding and net calculation
- **GIVEN** a JSON payload `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called and then `NetCents()` is invoked on the returned `SettlementReceipt`
- **THEN** `DecodeSettlement` returns the populated `SettlementReceipt` and `nil` error, and `NetCents()` returns `9750` (`10000 - (10000 * 250) / 10_000`).

#### Scenario: Unknown JSON field is rejected
- **GIVEN** a JSON payload containing an unexpected field `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DecodeSettlement` returns a non-nil `error` due to `DisallowUnknownFields()`.

#### Scenario: Trailing JSON token is rejected
- **GIVEN** a byte slice containing a valid JSON object followed by trailing data `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250} {"extra":1}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DecodeSettlement` returns a non-nil `error`.

#### Scenario: Empty or over-length TxID or AccountID fails validation
- **GIVEN** a `SettlementReceipt` where `TxID` is `""` or 129 bytes long, or `AccountID` is `""` or 129 bytes long
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`.

#### Scenario: Non-positive AmountCents fails validation
- **GIVEN** a `SettlementReceipt` with `AmountCents <= 0` (e.g., `0` or `-500`)
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`.

#### Scenario: Out-of-range FeeBps fails validation
- **GIVEN** a `SettlementReceipt` with `FeeBps < 0` (e.g., `-1`) or `FeeBps > 10_000` (e.g., `10_001`)
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`.

#### Scenario: Boundary values for FeeBps and identifier lengths succeed
- **GIVEN** a `SettlementReceipt` with 128-character `TxID` and `AccountID`, `AmountCents = 1`, and `FeeBps = 0` or `FeeBps = 10_000`
- **WHEN** `Validate()` and `NetCents()` are called
- **THEN** `Validate()` returns `nil`, and `NetCents()` returns `1` when `FeeBps = 0` and `0` when `FeeBps = 10_000`.
