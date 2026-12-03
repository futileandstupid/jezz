# Specification: `settle` Settlement Receipt Package (`spec.md`)

## 1. Overview

This specification defines the Go 1.24+ package `settle`, implemented in `settle/receipt.go` and verified in `settle/receipt_test.go`. The package provides strict JSON decoding, domain validation, and exact integer net-settlement calculation for financial settlement receipts.

All monetary calculations use exact `int64` integer arithmetic with zero floating-point operations (Article III). JSON decoding strictly disallows unknown fields and rejects trailing tokens (Article II, Article IV).

---

## 2. Public API Contract

### Package & File Paths
- Package name: `settle`
- Implementation file: `settle/receipt.go`
- Test file: `settle/receipt_test.go`

### Exported Types, Methods, and Functions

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

## 3. Persona User Stories

### Story 1: Strict Settlement Decoding
As a payment settlement service engineer, I want to decode raw JSON payloads into a `SettlementReceipt` using a strict decoder that rejects unknown fields and trailing tokens, so that malformed or tampered payloads never enter the settlement ledger.

### Story 2: Receipt Validation
As a ledger risk analyst, I want every `SettlementReceipt` to be validated against explicit identifier length, positive amount, and basis-point bounds, so that invalid transactions are rejected with descriptive errors before posting.

### Story 3: Exact Integer Net Settlement Calculation
As a treasury reconciliation engineer, I want to compute net settlement cents using exact integer arithmetic without floating-point rounding, so that cent totals are deterministic and strictly conserved.

---

## 4. EARS Requirements

### 4.1 Validation (`Validate() error`)
- **REQ-VAL-01**: WHEN `Validate()` is called on a `SettlementReceipt` with an empty `TxID` (`len(r.TxID) == 0`) OR a `TxID` exceeding 128 bytes (`len(r.TxID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-02**: WHEN `Validate()` is called on a `SettlementReceipt` with an empty `AccountID` (`len(r.AccountID) == 0`) OR an `AccountID` exceeding 128 bytes (`len(r.AccountID) > 128`), THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-03**: WHEN `Validate()` is called on a `SettlementReceipt` with `AmountCents <= 0`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-04**: WHEN `Validate()` is called on a `SettlementReceipt` with `FeeBps < 0` OR `FeeBps > 10_000`, THE SYSTEM SHALL return a non-nil descriptive `error`.
- **REQ-VAL-05**: WHEN `Validate()` is called on a `SettlementReceipt` where `1 <= len(r.TxID) <= 128`, `1 <= len(r.AccountID) <= 128`, `r.AmountCents > 0`, and `0 <= r.FeeBps <= 10_000`, THE SYSTEM SHALL return `nil`.

### 4.2 Exact Net Calculation (`NetCents() int64`)
- **REQ-NET-01**: THE SYSTEM SHALL compute `NetCents()` using exact `int64` integer arithmetic as `r.AmountCents - (r.AmountCents * r.FeeBps) / 10_000` without using `float32` or `float64`.
- **REQ-NET-02**: WHEN `FeeBps == 0`, THE SYSTEM SHALL return `AmountCents` unchanged.
- **REQ-NET-03**: WHEN `FeeBps == 10_000`, THE SYSTEM SHALL return `0`.

### 4.3 Strict JSON Decoding (`DecodeSettlement(raw []byte) (SettlementReceipt, error)`)
- **REQ-DEC-01**: THE SYSTEM SHALL decode `raw` using `json.NewDecoder(bytes.NewReader(raw))` configured with `DisallowUnknownFields()`.
- **REQ-DEC-02**: WHEN `raw` contains any JSON field not declared on `SettlementReceipt`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-DEC-03**: WHEN `raw` contains trailing non-whitespace tokens after the first JSON value (e.g., a second JSON object, extra literal, or garbage bytes), THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-DEC-04**: WHEN `raw` is empty, whitespace-only, or syntactically malformed JSON, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-DEC-05**: WHEN `raw` decodes into a `SettlementReceipt` that fails `Validate()`, THE SYSTEM SHALL return a zero `SettlementReceipt` and a non-nil `error`.
- **REQ-DEC-06**: WHEN `raw` is a single valid JSON object with only known fields (optionally surrounded by whitespace) and passes `Validate()`, THE SYSTEM SHALL return the populated `SettlementReceipt` and `nil` error.

### 4.4 Code Quality & Verification
- **REQ-QUAL-01**: THE SYSTEM SHALL target Go 1.24+, return explicit `error` values, and never silently discard errors via `_`.
- **REQ-QUAL-02**: THE SYSTEM SHALL include comprehensive unit tests in `settle/receipt_test.go` covering valid flows, boundary conditions, arithmetic precision, unknown fields, trailing tokens, malformed JSON, and validation failures.

---

## 5. Acceptance Scenarios

#### Scenario: Decode valid settlement receipt and compute net cents
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a `nil` error and a `SettlementReceipt` with `TxID: "tx-001"`, `AccountID: "acct-42"`, `AmountCents: 10000`, `FeeBps: 250`
- **AND** calling `NetCents()` returns `9750` (`10000 - (10000 * 250) / 10_000`).

#### Scenario: Exact integer division for non-divisible fee calculation
- **GIVEN** a valid `SettlementReceipt` with `AmountCents: 1001` and `FeeBps: 333`
- **WHEN** `NetCents()` is called
- **THEN** it computes `1001 - (1001 * 333) / 10_000` using integer division (`1001 - 33`) and returns `968`.

#### Scenario: Zero and full basis-point fee boundaries
- **GIVEN** a valid `SettlementReceipt` with `AmountCents: 5000` and `FeeBps: 0`
- **WHEN** `Validate()` and `NetCents()` are called
- **THEN** `Validate()` returns `nil` and `NetCents()` returns `5000`.
- **GIVEN** a valid `SettlementReceipt` with `AmountCents: 5000` and `FeeBps: 10_000`
- **WHEN** `Validate()` and `NetCents()` are called
- **THEN** `Validate()` returns `nil` and `NetCents()` returns `0`.

#### Scenario: Maximum identifier length boundaries pass validation
- **GIVEN** a `SettlementReceipt` with `len(TxID) == 128`, `len(AccountID) == 128`, `AmountCents: 1`, and `FeeBps: 0`
- **WHEN** `Validate()` is called
- **THEN** it returns `nil`.

#### Scenario: Reject empty or oversized TxID and AccountID
- **GIVEN** a `SettlementReceipt` with `TxID: ""` OR `len(TxID) == 129` OR `AccountID: ""` OR `len(AccountID) == 129`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil descriptive `error`.

#### Scenario: Reject non-positive AmountCents and out-of-range FeeBps
- **GIVEN** a `SettlementReceipt` with `AmountCents: 0`, `AmountCents: -100`, `FeeBps: -1`, OR `FeeBps: 10_001`
- **WHEN** `Validate()` is called
- **THEN** it returns a non-nil descriptive `error`.

#### Scenario: Reject unknown JSON fields
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100,"extra":true}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Reject trailing tokens after valid JSON object
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100}{"tx_id":"tx-002"}` OR trailing garbage `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} trailing`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Allow benign trailing whitespace
- **GIVEN** raw JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100}  \n\t `
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns the decoded `SettlementReceipt` and `nil` error.

#### Scenario: Reject malformed JSON or empty input
- **GIVEN** empty bytes `[]byte("")`, whitespace `[]byte("   ")`, or malformed JSON `[]byte("{\"tx_id\":")`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`.

#### Scenario: Reject JSON that fails domain validation
- **GIVEN** syntactically valid JSON `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":0,"fee_bps":100}`
- **WHEN** `DecodeSettlement(raw)` is called
- **THEN** it returns a zero `SettlementReceipt` and a non-nil `error`.
