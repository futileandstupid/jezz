package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIDLength          = 128
	bpsDenominator int64 = 10_000
)

// SettlementReceipt represents a single settlement payload with exact cent and basis-point fields.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate checks that all fields of SettlementReceipt satisfy domain invariants.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIDLength {
		return fmt.Errorf("invalid tx_id: length must be between 1 and %d bytes", maxIDLength)
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIDLength {
		return fmt.Errorf("invalid account_id: length must be between 1 and %d bytes", maxIDLength)
	}
	if r.AmountCents <= 0 {
		return errors.New("invalid amount_cents: must be positive")
	}
	if r.FeeBps < 0 || r.FeeBps > bpsDenominator {
		return fmt.Errorf("invalid fee_bps: must be between 0 and %d", bpsDenominator)
	}
	return nil
}

// NetCents computes the exact net settlement amount in cents using integer arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/bpsDenominator
}

// DecodeSettlement strictly decodes a single JSON object into a validated SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	if _, err := dec.Token(); err == nil {
		return SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing JSON token")
	} else if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: trailing data: %w", err)
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return receipt, nil
}
