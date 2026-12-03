package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	MaxIDLen       = 128
	MaxFeeBps      = 10000
	MaxPayloadSize = 65536
)

var ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")
var ErrInvalidPayloadSize = errors.New("settlement payload size out of bounds")
var ErrTrailingTokens = errors.New("settlement payload contains trailing tokens")

type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > MaxIDLen {
		return ErrInvalidSettlement
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > MaxIDLen {
		return ErrInvalidSettlement
	}
	if r.AmountCents <= 0 || r.FeeBps < 0 || r.FeeBps > MaxFeeBps {
		return ErrInvalidSettlement
	}
	return nil
}

func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/MaxFeeBps
}

func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > MaxPayloadSize {
		return SettlementReceipt{}, ErrInvalidPayloadSize
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}
	var trailing json.RawMessage
	err := dec.Decode(&trailing)
	if err == nil {
		return SettlementReceipt{}, ErrTrailingTokens
	}
	if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("decode trailing settlement: %w", err)
	}
	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return receipt, nil
}
