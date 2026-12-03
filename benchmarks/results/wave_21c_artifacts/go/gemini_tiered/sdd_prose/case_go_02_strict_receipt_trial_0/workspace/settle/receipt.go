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
	minFeeBps      = 0
	maxFeeBps      = 10_000
	bpsDenominator = 10_000
)

// SettlementReceipt represents a financial settlement transaction payload.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces identifier byte-length, positive amount, and basis-point bounds.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIDBytes {
		return fmt.Errorf("invalid tx_id length %d: must be between 1 and %d bytes", len(r.TxID), maxIDBytes)
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIDBytes {
		return fmt.Errorf("invalid account_id length %d: must be between 1 and %d bytes", len(r.AccountID), maxIDBytes)
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("invalid amount_cents %d: must be positive", r.AmountCents)
	}
	if r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps {
		return fmt.Errorf("invalid fee_bps %d: must be between %d and %d", r.FeeBps, minFeeBps, maxFeeBps)
	}
	return nil
}

// NetCents computes the net settlement amount using exact int64 arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}

// DecodeSettlement strictly decodes a single JSON object into a validated SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		if err != nil {
			return SettlementReceipt{}, fmt.Errorf("trailing data after settlement receipt: %w", err)
		}
		return SettlementReceipt{}, errors.New("unexpected trailing JSON value after settlement receipt")
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement receipt: %w", err)
	}

	return receipt, nil
}
