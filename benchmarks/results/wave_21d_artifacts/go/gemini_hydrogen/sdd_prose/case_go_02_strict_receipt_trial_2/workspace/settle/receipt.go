package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIDBytes     = 128
	maxFeeBps      = 10_000
	bpsDenominator = 10_000
)

// SettlementReceipt represents a settlement payload with strict validation and exact integer fee calculation.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces identifier bounds, positive monetary amounts, and valid basis-point fee ranges.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIDBytes {
		return fmt.Errorf("tx_id length %d must be between 1 and %d bytes", len(r.TxID), maxIDBytes)
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIDBytes {
		return fmt.Errorf("account_id length %d must be between 1 and %d bytes", len(r.AccountID), maxIDBytes)
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("amount_cents %d must be greater than 0", r.AmountCents)
	}
	if r.FeeBps < 0 || r.FeeBps > maxFeeBps {
		return fmt.Errorf("fee_bps %d must be between 0 and %d", r.FeeBps, maxFeeBps)
	}
	return nil
}

// NetCents computes the net settlement payout using exact integer arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}

// DecodeSettlement decodes a single JSON object into a validated SettlementReceipt, rejecting unknown fields and trailing tokens.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); err != nil {
		if !errors.Is(err, io.EOF) {
			return SettlementReceipt{}, fmt.Errorf("decode settlement: trailing data: %w", err)
		}
	} else {
		return SettlementReceipt{}, errors.New("decode settlement: trailing JSON token")
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return receipt, nil
}
