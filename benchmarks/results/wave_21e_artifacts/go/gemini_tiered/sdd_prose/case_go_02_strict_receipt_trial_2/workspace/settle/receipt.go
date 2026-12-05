package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIdentifierLength = 128
	maxFeeBps           = int64(10_000)
)

// SettlementReceipt represents a monetary settlement receipt with exact cent accounting.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate checks that all fields of SettlementReceipt satisfy domain invariants.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIdentifierLength {
		return fmt.Errorf("invalid tx_id length %d: must be between 1 and %d", len(r.TxID), maxIdentifierLength)
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierLength {
		return fmt.Errorf("invalid account_id length %d: must be between 1 and %d", len(r.AccountID), maxIdentifierLength)
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("invalid amount_cents %d: must be positive", r.AmountCents)
	}
	if r.FeeBps < 0 || r.FeeBps > maxFeeBps {
		return fmt.Errorf("invalid fee_bps %d: must be between 0 and %d", r.FeeBps, maxFeeBps)
	}
	return nil
}

// NetCents computes the net settlement amount in cents using exact integer arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / maxFeeBps
	return r.AmountCents - feeCents
}

// DecodeSettlement decodes a single JSON object into a validated SettlementReceipt,
// rejecting unknown fields and trailing tokens.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		if err != nil {
			return SettlementReceipt{}, fmt.Errorf("decode settlement trailing data: %w", err)
		}
		return SettlementReceipt{}, fmt.Errorf("decode settlement: unexpected trailing token")
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return receipt, nil
}
