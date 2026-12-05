# Specification: `settle` Settlement Receipt Package

## 1. Overview

This specification defines the Go package `settle` (targeting Go 1.24+) implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides strict JSON decoding, domain validation, and exact integer net-amount computation for financial settlement receipts without floating-point arithmetic.

## 2. Exact Public API Signatures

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

## 3. Persona User Stories

### US-1: Strict Settlement Decoding
As a **Payment Ingestion Engineer**, I want to decode raw JSON payloads into a `SettlementReceipt` using a strict decoder that rejects unknown fields and trailing tokens, so that malformed or tampered payloads never enter the settlement ledger.

### US-2: Receipt Validation
As a **Risk & Compliance Engineer**, I want `SettlementReceipt.Validate()` to enforce identifier length bounds, positive monetary amounts, and valid basis-point fee ranges, so that invalid settlement records are caught with descriptive errors before processing.

### US-3: Exact Integer Net Settlement Calculation
As a **Ledger Accounting Engineer**, I want `SettlementReceipt.NetCents()` to compute the net settlement amount using exact `int64` arithmetic without floating-point rounding, so that monetary cents are strictly conserved.

### US-4: Automated Verification
As a **Platform Reliability Engineer**, I want comprehensive `go test` unit tests in `settle/receipt_test.go` covering nominal and boundary cases, so that regressions in decoding, validation, or fee arithmetic are prevented.

## 4. Requirements (EARS)

### R-1: Data Model & Target Runtime
- **REQ-1.1**: THE SYSTEM SHALL target Go 1.24+ and define package `settle` in `settle/receipt.go`.
- **REQ-1.2**: THE SYSTEM SHALL define `type SettlementReceipt struct` with exact fields and JSON tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

### R-2: Validation (`Validate() error`)
- **REQ-2.1**: WHEN `Validate()` is called on a `SettlementReceipt` whose `TxID` is empty (`len(TxID) == 0`) or exceeds 128 bytes (`len(TxID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.2**: WHEN `Validate()` is called on a `SettlementReceipt` whose `AccountID` is empty (`len(AccountID) == 0`) or exceeds 128 bytes (`len(AccountID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.3**: WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.4**: WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2.5**: WHEN `Validate()` is called on a `SettlementReceipt` satisfying `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### R-3: Exact Integer Net Calculation (`NetCents() int64`)
- **REQ-3.1**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` using exact `int64` integer arithmetic.
- **REQ-3.2**: THE SYSTEM SHALL NOT use floating-point types (`float32`, `float64`) anywhere in `NetCents()` or fee computation.

### R-4: Strict JSON Decoding (`DecodeSettlement(raw []byte) (SettlementReceipt, error)`)
- **REQ-4.1**: WHEN `DecodeSettlement(raw)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder` configured with `DisallowUnknownFields()`.
- **REQ-4.2**: WHEN `raw` contains any JSON field not declared on `SettlementReceipt`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil descriptive `error`.
- **REQ-4.3**: WHEN `raw` contains malformed JSON, wrong field types, or empty input, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil descriptive `error`.
- **REQ-4.4**: WHEN `raw` contains any trailing non-whitespace tokens after the first JSON object (e.g., a second JSON object, trailing garbage, or extra primitive), THE SYSTEM SHALL reject the payload and return a zero `SettlementReceipt` and a non-nil descriptive `error`.
- **REQ-4.5**: WHEN JSON decoding succeeds with no trailing tokens, THE SYSTEM SHALL invoke `Validate()` on the decoded `SettlementReceipt` and, if `Validate()` returns an error, return a zero `SettlementReceipt` and that descriptive `error`.
- **REQ-4.6**: WHEN `raw` is a single valid JSON object with only known fields, no trailing tokens (optional trailing whitespace allowed), and passes `Validate()`, THE SYSTEM SHALL return the populated `SettlementReceipt` and a `nil` error.

### R-5: Error Handling & Verification
- **REQ-5.1**: THE SYSTEM SHALL propagate all errors explicitly without discarding errors via `_`.
- **REQ-5.2**: THE SYSTEM SHALL provide unit tests in `settle/receipt_test.go` covering all normal flows, boundary values, malformed JSON, unknown fields, trailing tokens, and exact integer arithmetic.

## 5. Acceptance Scenarios

#### Scenario: Valid settlement receipt decodes and validates
- **GIVEN** a JSON payload `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a `SettlementReceipt` with `TxID == "tx-100"`, `AccountID == "acct-42"`, `AmountCents == 10000`, `FeeBps == 250`, and a `nil` error
- **AND** `NetCents()` returns `9750`.

#### Scenario: Trailing whitespace is permitted while trailing tokens are rejected
- **GIVEN** a valid JSON payload followed only by spaces and newlines `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":500,"fee_bps":0}   \n`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it succeeds and returns a `nil` error.

#### Scenario: Trailing JSON token is rejected
- **GIVEN** a payload with two JSON values `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":500,"fee_bps":0}{"extra":1}` or trailing text `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":500,"fee_bps":0} trailing`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil descriptive `error`.

#### Scenario: Unknown JSON field is rejected
- **GIVEN** a JSON payload `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":500,"fee_bps":100,"currency":"USD"}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** `DisallowUnknownFields()` causes decoding to fail and `DecodeSettlement` returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Empty or oversized TxID or AccountID fails validation
- **GIVEN** a `SettlementReceipt` where `TxID` is `""` or 129 characters long, OR `AccountID` is `""` or 129 characters long
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil descriptive `error`.

#### Scenario: Boundary identifier length of 128 passes validation
- **GIVEN** a `SettlementReceipt` where `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, and `FeeBps == 0`
- **WHEN** `Validate()` is called
- **THEN** it returns `nil`.

#### Scenario: Non-positive AmountCents fails validation
- **GIVEN** a `SettlementReceipt` with valid `TxID`, `AccountID`, `FeeBps == 100`, and `AmountCents == 0` or `AmountCents == -50`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil descriptive `error`.

#### Scenario: Out-of-range FeeBps fails validation
- **GIVEN** a `SettlementReceipt` with valid `TxID`, `AccountID`, `AmountCents == 1000`, and `FeeBps == -1` or `FeeBps == 10001`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil descriptive `error`.

#### Scenario: Boundary FeeBps values compute exact integer NetCents
- **GIVEN** a `SettlementReceipt` with `AmountCents == 12345` and `FeeBps == 0`
- **WHEN** `NetCents()` is called
- **THEN** it returns `12345`
- **AND GIVEN** `AmountCents == 12345` and `FeeBps == 10_000`
- **WHEN** `NetCents()` is called
- **THEN** it returns `0`
- **AND GIVEN** `AmountCents == 1001` and `FeeBps == 333`
- **WHEN** `NetCents()` is called
- **THEN** it returns `1001 - (1001 * 333) / 10000` which equals `968` using exact integer division.

#### Scenario: Malformed JSON or empty payload fails decoding
- **GIVEN** an empty byte slice `[]byte{}` or truncated JSON `[]byte("{\"tx_id\":")`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil descriptive `error`.
