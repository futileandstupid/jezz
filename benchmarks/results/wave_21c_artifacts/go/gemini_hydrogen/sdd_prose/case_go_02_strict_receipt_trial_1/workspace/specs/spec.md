# Specification: Settlement Receipt (`settle`)

## Overview

This specification defines the `settle` Go package (targeting Go 1.24+), implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides a strongly typed `SettlementReceipt` model, strict JSON decoding via `DecodeSettlement`, domain invariant validation via `Validate`, and exact integer net-amount computation via `NetCents`.

## Target Artifacts & Public Signatures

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

## User Stories

- **US-1 (Receipt Validation)**: As a settlement service developer, I want to validate `SettlementReceipt` fields against strict length and numeric bounds, so that invalid or out-of-range transaction records are rejected before processing.
- **US-2 (Exact Net Calculation)**: As a financial ledger engineer, I want to compute the net settlement amount in integer cents using exact integer division, so that no floating-point rounding errors occur.
- **US-3 (Strict JSON Decoding)**: As an API boundary maintainer, I want to decode raw JSON payloads into `SettlementReceipt` while rejecting unknown fields and trailing tokens, so that malformed or unexpected inputs cannot silently pass ingestion.

## Functional Requirements (EARS)

- **REQ-1**: WHEN `Validate()` is called on a `SettlementReceipt`, THE SYSTEM SHALL verify that `TxID` is non-empty and has length `<= 128`, `AccountID` is non-empty and has length `<= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, returning a descriptive non-nil `error` if any constraint is violated and `nil` otherwise.
- **REQ-2**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exact `int64` integer arithmetic without floating-point operations.
- **REQ-3**: WHEN `DecodeSettlement(raw []byte)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder` configured with `DisallowUnknownFields()`.
- **REQ-4**: WHEN `raw` contains any unknown JSON field, malformed JSON, or empty input, THE SYSTEM SHALL return a non-nil `error` from `DecodeSettlement(raw)`.
- **REQ-5**: WHEN `raw` contains trailing JSON tokens or non-whitespace trailing data after the decoded `SettlementReceipt` object, THE SYSTEM SHALL return a non-nil `error` from `DecodeSettlement(raw)`.
- **REQ-6**: WHEN all unit tests in `settle/receipt_test.go` are executed with `go test`, THE SYSTEM SHALL pass all normal-flow and edge-case assertions without discarding errors.

## Acceptance Scenarios

#### Scenario: Valid SettlementReceipt passes validation
- GIVEN a `SettlementReceipt` with `TxID: "tx-123"`, `AccountID: "acct-456"`, `AmountCents: 10000`, and `FeeBps: 250`
- WHEN `Validate()` is called
- THEN it returns `nil`

#### Scenario: Invalid TxID or AccountID fails validation
- GIVEN a `SettlementReceipt` where `TxID` is empty (`""`) or has length `129`, OR `AccountID` is empty (`""`) or has length `129`
- WHEN `Validate()` is called
- THEN it returns a non-nil `error` describing the invalid field

#### Scenario: Invalid AmountCents or FeeBps fails validation
- GIVEN a `SettlementReceipt` with `AmountCents <= 0`, OR `FeeBps < 0`, OR `FeeBps > 10_000`
- WHEN `Validate()` is called
- THEN it returns a non-nil `error` describing the out-of-range value

#### Scenario: Exact integer NetCents calculation
- GIVEN a `SettlementReceipt` with `AmountCents: 1005` and `FeeBps: 250` (2.5%)
- WHEN `NetCents()` is called
- THEN it computes `1005 - (1005 * 250) / 10_000 = 1005 - 25 = 980` using exact integer arithmetic

#### Scenario: NetCents boundary values (0 bps and 10_000 bps)
- GIVEN a `SettlementReceipt` with `AmountCents: 5000` and `FeeBps: 0`
- WHEN `NetCents()` is called
- THEN it returns `5000`
- GIVEN a `SettlementReceipt` with `AmountCents: 5000` and `FeeBps: 10_000`
- WHEN `NetCents()` is called
- THEN it returns `0`

#### Scenario: DecodeSettlement decodes valid JSON payload
- GIVEN a JSON byte slice `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":2500,"fee_bps":100}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns the populated `SettlementReceipt` and a `nil` error

#### Scenario: DecodeSettlement rejects unknown JSON fields
- GIVEN a JSON byte slice containing an unexpected field such as `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":2500,"fee_bps":100,"extra":"bad"}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a non-nil `error`

#### Scenario: DecodeSettlement rejects trailing tokens
- GIVEN a byte slice with a valid JSON object followed by another token, such as `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":2500,"fee_bps":100} {"extra":1}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a non-nil `error`
