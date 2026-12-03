package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIDLength    = 128
	maxFeeBps      = 10000
	maxPayloadSize = 65536
)

// ErrInvalidSettlement indicates that a settlement receipt failed domain validation.
var ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")

// SettlementReceipt represents a strict settlement transaction payload.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces domain bounds on SettlementReceipt fields.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIDLength {
		return ErrInvalidSettlement
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIDLength {
		return ErrInvalidSettlement
	}
	if r.AmountCents <= 0 {
		return ErrInvalidSettlement
	}
	if r.FeeBps < 0 || r.FeeBps > maxFeeBps {
		return ErrInvalidSettlement
	}
	return nil
}

// NetCents returns the settlement amount after deducting the fee in basis points.
func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/maxFeeBps
}

// DecodeSettlement strictly decodes and validates a JSON settlement receipt payload.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > maxPayloadSize {
		return SettlementReceipt{}, ErrInvalidSettlement
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}
	var trailing json.RawMessage
	if err := dec.Decode(&trailing); err != io.EOF {
		if err != nil {
			return SettlementReceipt{}, fmt.Errorf("trailing settlement token: %w", err)
		}
		return SettlementReceipt{}, ErrInvalidSettlement
	}
	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return receipt, nil
}
