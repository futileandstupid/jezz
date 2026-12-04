# Specification: Settlement Receipt Package (`settle`)

## 1. Overview
This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides a strictly typed `SettlementReceipt` model, deterministic validation, exact integer net-settlement calculation in cents, and strict JSON decoding that rejects unknown fields and trailing tokens.

## 2. Public API & Signatures

Package: `settle` (`settle/receipt.go`, `settle/receipt_test.go`)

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
As a payment settlement service engineer, I want `SettlementReceipt.Validate()` to enforce identifier bounds, positive monetary amounts, and valid basis-point fee ranges, so that malformed or out-of-range settlement records are rejected before processing.

### US-2: Exact Integer Net Settlement Calculation
As a financial ledger maintainer, I want `SettlementReceipt.NetCents()` to compute the net settlement amount using exact 64-bit integer arithmetic, so that no floating-point rounding drift occurs in monetary cent calculations.

### US-3: Strict JSON Decoding
As an API boundary owner, I want `DecodeSettlement(raw []byte)` to decode JSON payloads with `DisallowUnknownFields()` and reject trailing tokens, so that unexpected fields or concatenated payloads cannot silently bypass validation.

## 4. EARS Requirements

- **REQ-1 (Identifier Validation):** WHEN `SettlementReceipt.Validate()` is called with an empty `TxID`, an empty `AccountID`, `len(TxID) > 128`, or `len(AccountID) > 128`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2 (Amount Validation):** WHEN `SettlementReceipt.Validate()` is called with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-3 (Fee Basis Points Validation):** WHEN `SettlementReceipt.Validate()` is called with `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-4 (Valid Receipt):** WHEN `SettlementReceipt.Validate()` is called on a `SettlementReceipt` with `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.
- **REQ-5 (Exact Net Cents Arithmetic):** WHEN `SettlementReceipt.NetCents()` is called, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exact integer arithmetic without floating-point operations.
- **REQ-6 (Strict JSON Decoding):** WHEN `DecodeSettlement(raw []byte)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder` with `DisallowUnknownFields()`.
- **REQ-7 (Trailing Token Rejection):** WHEN `DecodeSettlement(raw []byte)` encounters any trailing JSON token or non-EOF data after the first JSON object, THE SYSTEM SHALL return a non-nil `error`.
- **REQ-8 (Post-Decode Validation):** WHEN `DecodeSettlement(raw []byte)` successfully decodes a single JSON object with no unknown fields and no trailing tokens, THE SYSTEM SHALL validate the resulting `SettlementReceipt` via `Validate()` and return any validation `error`.

## 5. Acceptance Scenarios

#### Scenario: Valid settlement receipt passes validation and computes exact net cents
- GIVEN a `SettlementReceipt` with `TxID: "tx-001"`, `AccountID: "acct-42"`, `AmountCents: 10_000`, and `FeeBps: 250`
- WHEN `Validate()` and `NetCents()` are called
- THEN `Validate()` returns `nil` and `NetCents()` returns `9750` (`10000 - (10000 * 250) / 10000`)

#### Scenario: Integer truncation in NetCents uses exact integer division
- GIVEN a `SettlementReceipt` with `AmountCents: 105` and `FeeBps: 100`
- WHEN `NetCents()` is called
- THEN `NetCents()` returns `104` (`105 - (105 * 100) / 10000 == 105 - 1`)

#### Scenario: Empty or over-length identifiers fail validation
- GIVEN a `SettlementReceipt` where `TxID` is `""` or 129 bytes long, or `AccountID` is `""` or 129 bytes long
- WHEN `Validate()` is called
- THEN `Validate()` returns a non-nil `error`

#### Scenario: Non-positive amount or out-of-range fee basis points fail validation
- GIVEN a `SettlementReceipt` with `AmountCents <= 0`, `FeeBps < 0`, or `FeeBps > 10_000`
- WHEN `Validate()` is called
- THEN `Validate()` returns a non-nil `error`

#### Scenario: Boundary values pass validation
- GIVEN a `SettlementReceipt` with `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, and `FeeBps == 0` or `FeeBps == 10_000`
- WHEN `Validate()` is called
- THEN `Validate()` returns `nil`

#### Scenario: DecodeSettlement decodes valid JSON payload
- GIVEN a JSON byte slice `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns the populated `SettlementReceipt` and a `nil` error

#### Scenario: DecodeSettlement rejects unknown JSON fields
- GIVEN a JSON byte slice `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150,"extra":true}`
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a non-nil `error`

#### Scenario: DecodeSettlement rejects trailing tokens
- GIVEN a JSON byte slice `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150}{"tx_id":"tx-2"}` or trailing non-whitespace tokens
- WHEN `DecodeSettlement(raw)` is called
- THEN it returns a non-nil `error`
