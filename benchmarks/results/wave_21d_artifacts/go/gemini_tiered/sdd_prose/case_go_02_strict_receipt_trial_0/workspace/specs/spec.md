# Specification: `settle` Settlement Receipt Package

## 1. Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` with comprehensive unit tests in `settle/receipt_test.go`. The package models monetary settlement receipts (`SettlementReceipt`), enforces strict domain validation rules, computes net settlement amounts using exact `int64` integer arithmetic (zero floating-point operations), and strictly decodes JSON payloads while rejecting unknown fields and trailing tokens.

## 2. Public Package, Type, and Function Signatures

- **Package**: `settle`
- **Source File**: `settle/receipt.go`
- **Test File**: `settle/receipt_test.go`
- **Target Toolchain**: Go 1.24+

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

### US-1: Strict JSON Ingestion of Settlement Receipts
As a **payments ingestion service**, I want to decode incoming raw JSON bytes into a validated `SettlementReceipt` using a strict decoder, so that malformed payloads, unexpected extra fields, or trailing JSON tokens are rejected immediately before entering the ledger.

### US-2: Domain Validation of Settlement Fields
As a **settlement ledger engineer**, I want `SettlementReceipt.Validate()` to enforce identifier length bounds, positive monetary amounts, and valid basis-point fee ranges, so that invalid or corrupted receipts never corrupt downstream accounting.

### US-3: Exact Integer Net Settlement Calculation
As a **financial reconciliation system**, I want `SettlementReceipt.NetCents()` to compute net cents purely with exact `int64` integer arithmetic, so that monetary calculations are deterministic and free from IEEE-754 floating-point rounding drift.

## 4. Functional Requirements (EARS)

### REQ-1: Receipt Data Model
- **REQ-1.1**: THE SYSTEM SHALL define `type SettlementReceipt struct` in package `settle` (`settle/receipt.go`) with exact fields and JSON struct tags: `TxID string` (`json:"tx_id"`), `AccountID string` (`json:"account_id"`), `AmountCents int64` (`json:"amount_cents"`), and `FeeBps int64` (`json:"fee_bps"`).

### REQ-2: Validation Rules (`Validate() error`)
- **REQ-2.1**: WHEN `Validate()` is called on a `SettlementReceipt` with `len(TxID) == 0` OR `len(TxID) > 128`, THE SYSTEM SHALL return a descriptive non-nil `error`.
- **REQ-2.2**: WHEN `Validate()` is called on a `SettlementReceipt` with `len(AccountID) == 0` OR `len(AccountID) > 128`, THE SYSTEM SHALL return a descriptive non-nil `error`.
- **REQ-2.3**: WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a descriptive non-nil `error`.
- **REQ-2.4**: WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` OR `FeeBps > 10_000`, THE SYSTEM SHALL return a descriptive non-nil `error`.
- **REQ-2.5**: WHEN `Validate()` is called on a `SettlementReceipt` satisfying `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### REQ-3: Exact Integer Net Calculation (`NetCents() int64`)
- **REQ-3.1**: WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL compute and return `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` using exact `int64` integer arithmetic without using `float32` or `float64`.

### REQ-4: Strict JSON Decoding (`DecodeSettlement(raw []byte) (SettlementReceipt, error)`)
- **REQ-4.1**: WHEN `DecodeSettlement(raw)` is invoked, THE SYSTEM SHALL construct a `json.NewDecoder(bytes.NewReader(raw))` and enable `DisallowUnknownFields()` prior to decoding.
- **REQ-4.2**: WHEN `raw` contains any JSON field not declared on `SettlementReceipt`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.3**: WHEN `raw` contains trailing JSON tokens or non-whitespace trailing bytes after the first JSON value, THE SYSTEM SHALL detect them via a subsequent decode check expecting `io.EOF` and return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.4**: WHEN `raw` is empty, whitespace-only, or syntactically invalid JSON, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-4.5**: WHEN JSON decoding succeeds with no trailing tokens, THE SYSTEM SHALL invoke `receipt.Validate()` and, if validation fails, return a zero `SettlementReceipt` and the validation `error`.
- **REQ-4.6**: WHEN JSON decoding and validation both succeed, THE SYSTEM SHALL return the populated `SettlementReceipt` and a `nil` error.
- **REQ-4.7**: THE SYSTEM SHALL NOT discard errors via `_` anywhere in `settle/receipt.go`.

### REQ-5: Verification & Unit Testing
- **REQ-5.1**: THE SYSTEM SHALL provide a Go test suite in `settle/receipt_test.go` covering all normal flows, boundary conditions, validation failures, exact integer arithmetic cases, unknown JSON fields, trailing tokens, and malformed JSON inputs.

## 5. Acceptance Scenarios

#### Scenario: Decode and validate a well-formed settlement receipt
- **GIVEN** a JSON payload `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a `SettlementReceipt` with `TxID="tx-001"`, `AccountID="acct-42"`, `AmountCents=10000`, `FeeBps=250` and a `nil` error
- **AND** `receipt.Validate()` returns `nil`
- **AND** `receipt.NetCents()` returns `9750`

#### Scenario: Exact integer division in NetCents without floating-point rounding
- **GIVEN** a valid `SettlementReceipt` with `AmountCents=999` and `FeeBps=333`
- **WHEN** `NetCents()` is called
- **THEN** `(999 * 333) / 10_000` evaluates to `33` via integer division
- **AND** `NetCents()` returns `999 - 33 = 966`

#### Scenario: Boundary fee basis points (0 bps and 10,000 bps)
- **GIVEN** a valid `SettlementReceipt` with `AmountCents=5000` and `FeeBps=0`
- **WHEN** `Validate()` and `NetCents()` are called
- **THEN** `Validate()` returns `nil` and `NetCents()` returns `5000`
- **GIVEN** a valid `SettlementReceipt` with `AmountCents=5000` and `FeeBps=10_000`
- **WHEN** `Validate()` and `NetCents()` are called
- **THEN** `Validate()` returns `nil` and `NetCents()` returns `0`

#### Scenario: Identifier length boundaries (128 bytes accepted, 0 or 129 rejected)
- **GIVEN** a `SettlementReceipt` where `TxID` has length 128 and `AccountID` has length 128, `AmountCents=1`, `FeeBps=0`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns `nil`
- **GIVEN** a `SettlementReceipt` where `TxID` is `""` or has length 129
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`
- **GIVEN** a `SettlementReceipt` where `AccountID` is `""` or has length 129
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`

#### Scenario: Reject non-positive AmountCents
- **GIVEN** a `SettlementReceipt` with `AmountCents=0` or `AmountCents=-100`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`

#### Scenario: Reject out-of-range FeeBps
- **GIVEN** a `SettlementReceipt` with `FeeBps=-1` or `FeeBps=10_001`
- **WHEN** `Validate()` is called
- **THEN** `Validate()` returns a non-nil `error`

#### Scenario: Reject unknown JSON fields
- **GIVEN** a JSON payload `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":100,"fee_bps":10,"extra":"unexpected"}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`

#### Scenario: Reject trailing JSON tokens or garbage
- **GIVEN** a JSON payload `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":100,"fee_bps":10}{"tx_id":"tx-2"}` or trailing `123` or trailing `invalid`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`

#### Scenario: Accept trailing whitespace after valid JSON object
- **GIVEN** a JSON payload `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":100,"fee_bps":10}  \n\t `
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns the decoded `SettlementReceipt` and a `nil` error

#### Scenario: Reject empty or malformed JSON
- **GIVEN** `raw` is empty (`[]byte{}`), whitespace-only, or malformed (`{"tx_id":`)
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`

#### Scenario: Reject syntactically valid JSON that fails domain validation
- **GIVEN** a JSON payload `{"tx_id":"","account_id":"acct-1","amount_cents":100,"fee_bps":10}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`
