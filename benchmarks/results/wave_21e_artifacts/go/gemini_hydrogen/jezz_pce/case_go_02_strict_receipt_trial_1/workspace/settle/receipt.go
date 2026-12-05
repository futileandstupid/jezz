package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const maxSettlementPayloadBytes = 65536

// ErrInvalidSettlement indicates a settlement receipt violates domain bounds.
var ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")

// ErrDecodeSettlement indicates a settlement receipt payload could not be decoded.
var ErrDecodeSettlement = errors.New("settlement receipt decode failed")

// SettlementReceipt represents a validated settlement transaction record.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate checks that all SettlementReceipt fields satisfy domain bounds.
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

// NetCents returns the settlement amount after deducting the basis-points fee.
func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/10_000
}

// DecodeSettlement strictly decodes a JSON settlement receipt and validates domain bounds.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > maxSettlementPayloadBytes {
		return SettlementReceipt{}, ErrDecodeSettlement
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var rec SettlementReceipt
	if err := dec.Decode(&rec); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}

	var trailing json.RawMessage
	if err := dec.Decode(&trailing); err != io.EOF {
		if err != nil {
			return SettlementReceipt{}, fmt.Errorf("trailing settlement token: %w", err)
		}
		return SettlementReceipt{}, ErrDecodeSettlement
	}

	if err := rec.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return rec, nil
}
