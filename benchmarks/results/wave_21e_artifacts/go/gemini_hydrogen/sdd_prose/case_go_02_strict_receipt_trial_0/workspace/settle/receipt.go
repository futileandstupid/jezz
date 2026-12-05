package settle

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
)

const (
	maxIdentifierBytes = 128
	maxFeeBasisPoints  = 10_000
)

// SettlementReceipt represents a single settlement transaction record.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces identifier length bounds, positive monetary amount, and valid fee basis points.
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
	if r.FeeBps < 0 || r.FeeBps > maxFeeBasisPoints {
		return fmt.Errorf("fee_bps must be between 0 and %d, got %d", maxFeeBasisPoints, r.FeeBps)
	}
	return nil
}

// NetCents computes the net settlement amount in integer cents without floating-point arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / maxFeeBasisPoints
	return r.AmountCents - feeCents
}

// DecodeSettlement decodes a single JSON object into a validated SettlementReceipt,
// rejecting unknown fields and trailing tokens.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var r SettlementReceipt
	if err := dec.Decode(&r); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	if tok, err := dec.Token(); err != io.EOF {
		if err == nil {
			return SettlementReceipt{}, fmt.Errorf("unexpected trailing JSON token %v", tok)
		}
		return SettlementReceipt{}, fmt.Errorf("trailing data after settlement receipt: %w", err)
	}

	if err := r.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return r, nil
}
