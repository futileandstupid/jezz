package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIDLength = 128
	maxFeeBps   = 10_000
)

// SettlementReceipt represents a financial settlement record.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate checks domain invariants on the SettlementReceipt.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 {
		return errors.New("tx_id must not be empty")
	}
	if len(r.TxID) > maxIDLength {
		return fmt.Errorf("tx_id length %d exceeds maximum %d", len(r.TxID), maxIDLength)
	}
	if len(r.AccountID) == 0 {
		return errors.New("account_id must not be empty")
	}
	if len(r.AccountID) > maxIDLength {
		return fmt.Errorf("account_id length %d exceeds maximum %d", len(r.AccountID), maxIDLength)
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("amount_cents must be positive, got %d", r.AmountCents)
	}
	if r.FeeBps < 0 || r.FeeBps > maxFeeBps {
		return fmt.Errorf("fee_bps must be between 0 and %d, got %d", maxFeeBps, r.FeeBps)
	}
	return nil
}

// NetCents computes the net settlement amount in integer cents using exact int64 arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	fee := (r.AmountCents * r.FeeBps) / maxFeeBps
	return r.AmountCents - fee
}

// DecodeSettlement strictly decodes a single JSON object into a SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); err == nil {
		return SettlementReceipt{}, errors.New("decode settlement: unexpected trailing JSON token")
	} else if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: trailing data: %w", err)
	}

	return receipt, nil
}
