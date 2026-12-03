package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	MaxIDLength     = 128
	MaxFeeBps       = 10000
	MaxPayloadBytes = 65536
)

var ErrInvalidReceipt = errors.New("settlement receipt failed domain bounds")
var ErrInvalidTxID = errors.New("tx_id must be non-empty and at most 128 bytes")
var ErrInvalidAccount = errors.New("account_id must be non-empty and at most 128 bytes")
var ErrInvalidAmount = errors.New("amount_cents must be positive")
var ErrInvalidFeeBps = errors.New("fee_bps must be within [0, 10000]")
var ErrEmptyPayload = errors.New("settlement payload is empty or exceeds maximum size")
var ErrTrailingToken = errors.New("unexpected trailing JSON token after settlement receipt")

type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > MaxIDLength {
		return ErrInvalidTxID
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > MaxIDLength {
		return ErrInvalidAccount
	}
	if r.AmountCents <= 0 {
		return ErrInvalidAmount
	}
	if r.FeeBps < 0 || r.FeeBps > MaxFeeBps {
		return ErrInvalidFeeBps
	}
	return nil
}

func (r SettlementReceipt) NetCents() int64 {
	return r.AmountCents - (r.AmountCents*r.FeeBps)/MaxFeeBps
}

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
	if err := dec.Decode(&trailing); !errors.Is(err, io.EOF) {
		if err != nil {
			return SettlementReceipt{}, fmt.Errorf("trailing settlement token: %w", err)
		}
		return SettlementReceipt{}, ErrTrailingToken
	}
	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("validate settlement: %w", err)
	}
	return receipt, nil
}
