# Specification: Go Package `settle` (`SettlementReceipt`)

## 1. Overview & Governance

This specification defines the `settle` Go package (targeting Go 1.24+) implemented in `settle/receipt.go` with unit tests in `settle/receipt_test.go`. The package provides strict JSON decoding, input validation, and exact integer-arithmetic net settlement calculation for `SettlementReceipt` records.

All monetary calculations MUST use exact `int64` integer arithmetic (no floating-point types). All errors MUST be returned explicitly and never discarded. JSON decoding MUST strictly reject unknown fields and trailing tokens.

## 2. Public Package, Types, and Function Signatures

### Package & Files
- Package name: `settle`
- Implementation file: `settle/receipt.go`
- Test file: `settle/receipt_test.go`

### Public Type
```go
package settle

type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}
```

### Public Methods & Functions
```go
func (r SettlementReceipt) Validate() error
func (r SettlementReceipt) NetCents() int64
func DecodeSettlement(raw []byte) (SettlementReceipt, error)
```

## 3. Persona User Stories

### US-1: Strict Settlement Decoding
As a **Payment Clearing Engineer**, I want to decode raw JSON payloads into a validated `SettlementReceipt` using `DecodeSettlement`, so that malformed JSON, unexpected fields, trailing tokens, and out-of-range values are rejected before entering the ledger.

### US-2: Receipt Field Validation
As a **Ledger Integrity Auditor**, I want `SettlementReceipt.Validate()` to enforce identifier presence, length bounds, positive cent amounts, and basis-point bounds, so that invalid settlement records cannot be processed.

### US-3: Exact Integer Net Settlement Calculation
As a **Financial Reconciliation Engineer**, I want `SettlementReceipt.NetCents()` to compute the net payout using exact integer arithmetic, so that rounding drift and floating-point precision errors are eliminated.

## 4. EARS Requirements

### REQ-1: Struct Schema & JSON Tags
THE SYSTEM SHALL define `type SettlementReceipt struct` in package `settle` (`settle/receipt.go`) with exact fields and JSON struct tags:
- `TxID string` tagged `` `json:"tx_id"` ``
- `AccountID string` tagged `` `json:"account_id"` ``
- `AmountCents int64` tagged `` `json:"amount_cents"` ``
- `FeeBps int64` tagged `` `json:"fee_bps"` ``

### REQ-2: `TxID` Validation
WHEN `Validate()` is called on a `SettlementReceipt` whose `TxID` is empty (`len(r.TxID) == 0`) or exceeds 128 bytes (`len(r.TxID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.

### REQ-3: `AccountID` Validation
WHEN `Validate()` is called on a `SettlementReceipt` whose `AccountID` is empty (`len(r.AccountID) == 0`) or exceeds 128 bytes (`len(r.AccountID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.

### REQ-4: `AmountCents` Validation
WHEN `Validate()` is called on a `SettlementReceipt` whose `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.

### REQ-5: `FeeBps` Validation
WHEN `Validate()` is called on a `SettlementReceipt` whose `FeeBps < 0` or `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.

### REQ-6: Valid Receipt Acceptance
WHEN `Validate()` is called on a `SettlementReceipt` with `1 <= len(TxID) <= 128`, `1 <= len(AccountID) <= 128`, `AmountCents > 0`, and `0 <= FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### REQ-7: Exact Integer `NetCents` Computation
WHEN `NetCents()` is called on a `SettlementReceipt`, THE SYSTEM SHALL return `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` computed strictly with `int64` integer arithmetic and without floating-point operations.

### REQ-8: Strict JSON Decoding with `DisallowUnknownFields`
WHEN `DecodeSettlement(raw []byte)` is called, THE SYSTEM SHALL decode `raw` using `json.NewDecoder(bytes.NewReader(raw))` with `dec.DisallowUnknownFields()` enabled.

### REQ-9: Rejection of Unknown JSON Fields
WHEN `DecodeSettlement(raw []byte)` receives a JSON object containing any field not defined on `SettlementReceipt`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.

### REQ-10: Rejection of Trailing Tokens
WHEN `DecodeSettlement(raw []byte)` receives input containing any non-whitespace trailing tokens after the first JSON value (such as a second JSON object, literal, or garbage bytes), THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.

### REQ-11: Rejection of Malformed or Empty JSON
WHEN `DecodeSettlement(raw []byte)` receives empty input, truncated JSON, or syntactically invalid JSON, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.

### REQ-12: Post-Decode Validation
WHEN `DecodeSettlement(raw []byte)` successfully decodes a single JSON object without unknown fields or trailing tokens, THE SYSTEM SHALL invoke `Validate()` on the decoded receipt; IF `Validate()` returns an error, THEN THE SYSTEM SHALL return a zero `SettlementReceipt` and that `error`.

### REQ-13: Automated Unit Test Suite
THE SYSTEM SHALL provide comprehensive Go unit tests in `settle/receipt_test.go` covering all validation rules, boundary values, exact integer `NetCents()` calculations, valid decoding, whitespace-only trailing bytes, unknown fields, trailing tokens, and malformed JSON.

## 5. Acceptance Scenarios

#### Scenario: Valid settlement receipt decoding and net calculation
GIVEN a raw JSON payload `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
WHEN `DecodeSettlement(raw)` is called
THEN it returns a `SettlementReceipt` with `TxID == "tx-001"`, `AccountID == "acct-42"`, `AmountCents == 10000`, `FeeBps == 250` and a `nil` error
AND calling `NetCents()` on the returned receipt returns `9750`.

#### Scenario: Trailing whitespace is allowed after JSON object
GIVEN a raw JSON payload `{"tx_id":"tx-002","account_id":"acct-42","amount_cents":5000,"fee_bps":0}   \n\t `
WHEN `DecodeSettlement(raw)` is called
THEN it returns the decoded `SettlementReceipt` and a `nil` error
AND `NetCents()` returns `5000`.

#### Scenario: Boundary values for identifiers and fee basis points
GIVEN a `SettlementReceipt` with `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents == 1`, and `FeeBps == 10_000`
WHEN `Validate()` is called
THEN it returns `nil`
AND `NetCents()` returns `0`.

#### Scenario: Exact integer truncation in `NetCents`
GIVEN a `SettlementReceipt` with `AmountCents == 100` and `FeeBps == 333`
WHEN `NetCents()` is called
THEN `(100 * 333) / 10_000` evaluates to `3` via integer division
AND `NetCents()` returns `97`.

#### Scenario: Empty or overlong `TxID` fails validation
GIVEN a `SettlementReceipt` with `TxID == ""` or `len(TxID) == 129`
WHEN `Validate()` is called
THEN it returns a non-nil `error`.

#### Scenario: Empty or overlong `AccountID` fails validation
GIVEN a `SettlementReceipt` with `AccountID == ""` or `len(AccountID) == 129`
WHEN `Validate()` is called
THEN it returns a non-nil `error`.

#### Scenario: Non-positive `AmountCents` fails validation
GIVEN a `SettlementReceipt` with `AmountCents == 0` or `AmountCents == -100`
WHEN `Validate()` is called
THEN it returns a non-nil `error`.

#### Scenario: Out-of-range `FeeBps` fails validation
GIVEN a `SettlementReceipt` with `FeeBps == -1` or `FeeBps == 10_001`
WHEN `Validate()` is called
THEN it returns a non-nil `error`.

#### Scenario: Unknown JSON field is rejected
GIVEN a raw JSON payload `{"tx_id":"tx-003","account_id":"acct-1","amount_cents":1000,"fee_bps":100,"extra":true}`
WHEN `DecodeSettlement(raw)` is called
THEN it returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Trailing JSON token is rejected
GIVEN a raw JSON payload `{"tx_id":"tx-004","account_id":"acct-1","amount_cents":1000,"fee_bps":100}{"tx_id":"tx-005"}`
WHEN `DecodeSettlement(raw)` is called
THEN it returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Trailing non-JSON garbage is rejected
GIVEN a raw JSON payload `{"tx_id":"tx-006","account_id":"acct-1","amount_cents":1000,"fee_bps":100} trailing`
WHEN `DecodeSettlement(raw)` is called
THEN it returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Malformed JSON or empty input is rejected
GIVEN an empty byte slice `[]byte{}` or malformed JSON `{"tx_id":`
WHEN `DecodeSettlement(raw)` is called
THEN it returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Valid JSON with invalid field values is rejected by `DecodeSettlement`
GIVEN a raw JSON payload `{"tx_id":"tx-007","account_id":"acct-1","amount_cents":0,"fee_bps":100}`
WHEN `DecodeSettlement(raw)` is called
THEN `DecodeSettlement` returns a zero `SettlementReceipt` and a non-nil `error` from `Validate()`.
