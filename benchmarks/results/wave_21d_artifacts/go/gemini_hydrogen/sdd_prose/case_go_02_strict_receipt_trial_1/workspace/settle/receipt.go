package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIDLen       = 128
	bpsDenominator = int64(10_000)
)

// SettlementReceipt represents a single financial settlement record.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces identifier bounds, positive amount, and valid fee basis points.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIDLen {
		return fmt.Errorf("tx_id length must be between 1 and %d", maxIDLen)
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIDLen {
		return fmt.Errorf("account_id length must be between 1 and %d", maxIDLen)
	}
	if r.AmountCents <= 0 {
		return errors.New("amount_cents must be positive")
	}
	if r.FeeBps < 0 || r.FeeBps > bpsDenominator {
		return fmt.Errorf("fee_bps must be between 0 and %d", bpsDenominator)
	}
	return nil
}

// NetCents computes the net settlement amount using exact int64 arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}

// DecodeSettlement strictly decodes a single SettlementReceipt JSON object and validates it.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var r SettlementReceipt
	if err := dec.Decode(&r); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); err != io.EOF {
		if err == nil {
			return SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing token")
		}
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: trailing input: %w", err)
	}

	if err := r.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return r, nil
}
