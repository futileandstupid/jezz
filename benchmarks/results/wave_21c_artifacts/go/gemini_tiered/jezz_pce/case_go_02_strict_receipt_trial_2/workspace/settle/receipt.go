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
	maxFeeBps      = 10_000
	maxPayloadSize = 65536
)

var ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")
var ErrInvalidPayload = errors.New("settlement payload failed bounds or syntax")
var ErrTrailingToken = errors.New("settlement payload contains trailing JSON token")

type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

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

func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/maxFeeBps
}

func ensureNoTrailingToken(dec *json.Decoder) error {
	var extra json.RawMessage
	err := dec.Decode(&extra)
	if errors.Is(err, io.EOF) {
		return nil
	}
	if err != nil {
		return fmt.Errorf("trailing token: %w", err)
	}
	return ErrTrailingToken
}

func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > maxPayloadSize {
		return SettlementReceipt{}, ErrInvalidPayload
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}
	if err := ensureNoTrailingToken(dec); err != nil {
		return SettlementReceipt{}, err
	}
	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return receipt, nil
}
