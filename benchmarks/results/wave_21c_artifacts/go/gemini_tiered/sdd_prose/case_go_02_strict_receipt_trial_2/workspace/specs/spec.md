# Specification: Go `settle` Package (`SettlementReceipt`)

## 1. Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package models financial settlement receipts, enforces strict JSON decoding with unknown-field and trailing-token rejection, validates field invariants, and computes net settlement amounts in exact `int64` integer cents without floating-point arithmetic.

## 2. Public API & File Layout

- **Package**: `settle`
- **Implementation file**: `settle/receipt.go`
- **Test file**: `settle/receipt_test.go`
- **Target runtime**: Go 1.24+

### Exact Public Signatures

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

- **US-1 (Settlement Ingestion Engineer)**: As a settlement ingestion engineer, I want to decode raw JSON payloads into a `SettlementReceipt` using strict decoding that rejects unknown fields and trailing tokens, so that malformed or injected payloads cannot enter the ledger pipeline.
- **US-2 (Payments Risk Analyst)**: As a payments risk analyst, I want `SettlementReceipt.Validate()` to enforce non-empty, length-bounded identifiers (`TxID`, `AccountID`), positive `AmountCents`, and bounded basis-point fees (`0 <= FeeBps <= 10_000`), so that invalid or corrupted receipts are rejected with descriptive errors before settlement.
- **US-3 (Ledger Accounting Engineer)**: As a ledger accounting engineer, I want `SettlementReceipt.NetCents()` to calculate net settlement cents using exact `int64` integer arithmetic (`AmountCents - (AmountCents * FeeBps) / 10_000`), so that monetary cent values are strictly conserved without floating-point rounding drift.

## 4. EARS Functional & Non-Functional Requirements

- **REQ-1 (Identifier Validation — `TxID`)**: WHEN `Validate()` is called on a `SettlementReceipt` whose `TxID` is empty (`len(TxID) == 0`) or exceeds 128 bytes (`len(TxID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-2 (Identifier Validation — `AccountID`)**: WHEN `Validate()` is called on a `SettlementReceipt` whose `AccountID` is empty (`len(AccountID) == 0`) or exceeds 128 bytes (`len(AccountID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-3 (Amount Validation)**: WHEN `Validate()` is called on a `SettlementReceipt` whose `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-4 (Fee Basis Points Validation)**: WHEN `Validate()` is called on a `SettlementReceipt` whose `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-5 (Valid Receipt Acceptance)**: WHEN `Validate()` is called on a `SettlementReceipt` with `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.
- **REQ-6 (Exact Integer Net Calculation)**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `AmountCents - (AmountCents * FeeBps) / 10_000` using exclusively `int64` integer arithmetic and zero floating-point operations.
- **REQ-7 (Strict JSON Decoding — Unknown Fields)**: WHEN `DecodeSettlement(raw)` decodes JSON input, THE SYSTEM SHALL use `json.NewDecoder` configured with `DisallowUnknownFields()`, and WHEN any unrecognized JSON field is present, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- **REQ-8 (Strict JSON Decoding — Trailing Tokens)**: WHEN `DecodeSettlement(raw)` finishes decoding the primary JSON object, THE SYSTEM SHALL attempt to read any subsequent token from the decoder, and WHEN trailing non-whitespace tokens exist (i.e., the follow-up decode does not yield `io.EOF`), THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil `error`.
- **REQ-9 (Strict JSON Decoding — Malformed & Invalid Payloads)**: WHEN `DecodeSettlement(raw)` receives empty input, malformed JSON, wrong field types, or a receipt that fails `Validate()`, THE SYSTEM SHALL return a zero-value `SettlementReceipt` and a non-nil descriptive `error`.
- **REQ-10 (Error Handling & Test Coverage)**: THE SYSTEM SHALL return explicit `error` values without discarding errors via `_`, and `settle/receipt_test.go` SHALL cover valid flows, boundary values, unknown fields, trailing tokens, malformed JSON, and exact integer arithmetic edge cases.

## 5. Acceptance Scenarios

#### Scenario: Decode and validate a well-formed settlement receipt
- **GIVEN** a valid JSON payload `{"tx_id":"tx_001","account_id":"acct_42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a `SettlementReceipt{TxID: "tx_001", AccountID: "acct_42", AmountCents: 10000, FeeBps: 250}` and a `nil` error
- **AND** `Validate()` returns `nil`
- **AND** `NetCents()` returns `9750`

#### Scenario: Accept boundary values for identifiers and fee basis points
- **GIVEN** a `SettlementReceipt` with `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, and `FeeBps == 0` (or `FeeBps == 10_000`)
- **WHEN** `Validate()` is invoked
- **THEN** it returns `nil`
- **AND** `NetCents()` returns `1` when `FeeBps == 0` and `0` when `FeeBps == 10_000`

#### Scenario: Reject invalid `TxID` or `AccountID`
- **GIVEN** a `SettlementReceipt` where `TxID` is `""` or has length `129`, or `AccountID` is `""` or has length `129`
- **WHEN** `Validate()` is invoked
- **THEN** it returns a non-nil descriptive `error`

#### Scenario: Reject non-positive `AmountCents` or out-of-range `FeeBps`
- **GIVEN** a `SettlementReceipt` where `AmountCents <= 0`, or `FeeBps < 0`, or `FeeBps > 10_000`
- **WHEN** `Validate()` is invoked
- **THEN** it returns a non-nil descriptive `error`

#### Scenario: Exact integer truncation in `NetCents()`
- **GIVEN** a `SettlementReceipt` with `AmountCents: 333` and `FeeBps: 100` (1%)
- **WHEN** `NetCents()` is invoked
- **THEN** `(333 * 100) / 10_000` evaluates via integer division to `3` and `NetCents()` returns `330`

#### Scenario: Reject unknown JSON fields during decoding
- **GIVEN** a JSON payload `{"tx_id":"tx_001","account_id":"acct_42","amount_cents":5000,"fee_bps":100,"extra":"unexpected"}`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero-value `SettlementReceipt` and a non-nil `error`

#### Scenario: Reject trailing tokens after a valid JSON object
- **GIVEN** a payload `{"tx_id":"tx_001","account_id":"acct_42","amount_cents":5000,"fee_bps":100} {"tx_id":"tx_002"}` (or trailing literal such as `123` or `garbage`)
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero-value `SettlementReceipt` and a non-nil `error`

#### Scenario: Allow trailing whitespace after a valid JSON object
- **GIVEN** a valid JSON payload followed only by whitespace/newlines (e.g., `" \n\t "`)
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it succeeds and returns the decoded `SettlementReceipt` with a `nil` error

#### Scenario: Reject empty or malformed JSON input
- **GIVEN** empty bytes `[]byte("")` or malformed JSON `[]byte("{\"tx_id\":")`
- **WHEN** `DecodeSettlement(raw)` is invoked
- **THEN** it returns a zero-value `SettlementReceipt` and a non-nil `error`
