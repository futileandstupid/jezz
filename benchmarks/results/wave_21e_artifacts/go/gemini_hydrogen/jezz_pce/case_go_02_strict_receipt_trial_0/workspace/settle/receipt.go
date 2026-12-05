package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

// ErrInvalidSettlement indicates a settlement receipt failed domain bounds validation.
var ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")

// SettlementReceipt represents a strict settlement receipt payload.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate checks domain bounds for all fields on SettlementReceipt.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > 128 {
		return ErrInvalidSettlement
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > 128 {
		return ErrInvalidSettlement
	}
	if r.AmountCents <= 0 {
		return ErrInvalidSettlement
	}
	if r.FeeBps < 0 || r.FeeBps > 10_000 {
		return ErrInvalidSettlement
	}
	return nil
}

// NetCents returns the settlement amount after deducting the fee in basis points.
func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/10_000
}

// DecodeSettlement strictly decodes and validates a single JSON SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > 65536 {
		return SettlementReceipt{}, ErrInvalidSettlement
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var req SettlementReceipt
	if err := dec.Decode(&req); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}
	var trailing json.RawMessage
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		if err != nil {
			return SettlementReceipt{}, fmt.Errorf("trailing settlement token: %w", err)
		}
		return SettlementReceipt{}, ErrInvalidSettlement
	}
	if err := req.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return req, nil
}
