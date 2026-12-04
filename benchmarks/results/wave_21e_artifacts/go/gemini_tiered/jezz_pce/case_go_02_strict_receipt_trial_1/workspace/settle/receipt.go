package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	MaxIDLen        = 128
	MaxFeeBps       = 10000
	MaxPayloadBytes = 65536
)

var (
	ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")
	ErrTrailingTokens    = errors.New("settlement payload contains trailing JSON tokens")
	ErrEmptyPayload      = errors.New("settlement payload is empty or exceeds size limit")
)

// SettlementReceipt represents a strictly validated settlement payload.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces domain bounds for SettlementReceipt fields.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > MaxIDLen {
		return ErrInvalidSettlement
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > MaxIDLen {
		return ErrInvalidSettlement
	}
	if r.AmountCents <= 0 {
		return ErrInvalidSettlement
	}
	if r.FeeBps < 0 || r.FeeBps > MaxFeeBps {
		return ErrInvalidSettlement
	}
	return nil
}

// NetCents returns the settlement amount in cents after deducting the fee.
func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/MaxFeeBps
}

// DecodeSettlement strictly decodes and validates a JSON settlement receipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > MaxPayloadBytes {
		return SettlementReceipt{}, ErrEmptyPayload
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
		return SettlementReceipt{}, ErrTrailingTokens
	}
	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return receipt, nil
}
