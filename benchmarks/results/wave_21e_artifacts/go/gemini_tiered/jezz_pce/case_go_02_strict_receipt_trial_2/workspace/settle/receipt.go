package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxReceiptIDLen   = 128
	maxFeeBps         = 10000
	maxPayloadBytes   = 65536
	feeBpsDenominator = 10000
)

var (
	ErrInvalidSettlement = errors.New("settlement receipt failed domain bounds")
	ErrInvalidPayload    = errors.New("settlement payload is invalid")
	ErrTrailingTokens    = errors.New("settlement payload contains trailing tokens")
)

type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxReceiptIDLen {
		return ErrInvalidSettlement
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxReceiptIDLen {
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
	return r.AmountCents - (r.AmountCents*r.FeeBps)/feeBpsDenominator
}

func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	if len(raw) == 0 || len(raw) > maxPayloadBytes {
		return SettlementReceipt{}, ErrInvalidPayload
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}
	var trailing json.RawMessage
	if err := dec.Decode(&trailing); err != io.EOF {
		if err == nil {
			return SettlementReceipt{}, ErrTrailingTokens
		}
		return SettlementReceipt{}, fmt.Errorf("trailing settlement token: %w", err)
	}
	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return receipt, nil
}
