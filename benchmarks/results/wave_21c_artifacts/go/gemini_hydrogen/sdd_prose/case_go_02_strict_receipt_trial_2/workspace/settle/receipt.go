package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIdentifierBytes = 128
	minFeeBps          = 0
	maxFeeBps          = 10_000
	bpsDenominator     = 10_000
)

// SettlementReceipt represents a validated payment settlement record.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces length and numeric domain bounds on SettlementReceipt.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIdentifierBytes {
		return fmt.Errorf("tx_id length must be between 1 and %d bytes, got %d", maxIdentifierBytes, len(r.TxID))
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierBytes {
		return fmt.Errorf("account_id length must be between 1 and %d bytes, got %d", maxIdentifierBytes, len(r.AccountID))
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("amount_cents must be positive, got %d", r.AmountCents)
	}
	if r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps {
		return fmt.Errorf("fee_bps must be between %d and %d, got %d", minFeeBps, maxFeeBps, r.FeeBps)
	}
	return nil
}

// NetCents computes the net settlement amount in integer cents using exact int64 arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}

// DecodeSettlement strictly decodes a single JSON object into a validated SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var r SettlementReceipt
	if err := dec.Decode(&r); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		if err == nil {
			return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: unexpected trailing JSON value")
		}
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: trailing data: %w", err)
	}

	if err := r.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return r, nil
}
