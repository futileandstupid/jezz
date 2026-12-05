package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

// ErrInvalidSettlement indicates a settlement receipt failed domain validation.
var ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")

// ErrTrailingToken indicates unexpected trailing data after the JSON object.
var ErrTrailingToken = errors.New("unexpected trailing JSON token")

// SettlementReceipt represents a strict settlement receipt payload.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces domain bounds on SettlementReceipt fields.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > 128 {
		return ErrInvalidSettlement
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > 128 {
		return ErrInvalidSettlement
	}
	if r.AmountCents <= 0 || r.FeeBps < 0 || r.FeeBps > 10000 {
		return ErrInvalidSettlement
	}
	return nil
}

// NetCents computes the net settlement amount in cents after deducting fee basis points.
func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/10000
}

// DecodeSettlement strictly decodes and validates a JSON-encoded SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > 65536 {
		return SettlementReceipt{}, ErrInvalidSettlement
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}
	if err := ensureNoTrailingTokens(dec); err != nil {
		return SettlementReceipt{}, err
	}
	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return receipt, nil
}

func ensureNoTrailingTokens(dec *json.Decoder) error {
	var extra json.RawMessage
	err := dec.Decode(&extra)
	if errors.Is(err, io.EOF) {
		return nil
	}
	if err != nil {
		return fmt.Errorf("trailing token check: %w", err)
	}
	return ErrTrailingToken
}
