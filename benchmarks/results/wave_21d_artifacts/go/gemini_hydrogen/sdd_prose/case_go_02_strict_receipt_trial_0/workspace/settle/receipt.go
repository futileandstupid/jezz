package settle

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

const (
	maxIdentifierBytes = 128
	bpsDenominator     = int64(10_000)
)

// SettlementReceipt represents a financial settlement record with exact cent and basis-point fields.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces identifier bounds, positive amount, and basis-point fee range.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIdentifierBytes {
		return fmt.Errorf("tx_id must be 1..%d bytes", maxIdentifierBytes)
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierBytes {
		return fmt.Errorf("account_id must be 1..%d bytes", maxIdentifierBytes)
	}
	if r.AmountCents <= 0 {
		return errors.New("amount_cents must be positive")
	}
	if r.FeeBps < 0 || r.FeeBps > bpsDenominator {
		return fmt.Errorf("fee_bps must be within 0..%d", bpsDenominator)
	}
	return nil
}

// NetCents computes net settlement cents using exact int64 integer arithmetic.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}

// DecodeSettlement strictly decodes a single JSON SettlementReceipt and validates it.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var r SettlementReceipt
	if err := dec.Decode(&r); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); err == nil {
		return SettlementReceipt{}, errors.New("decode settlement receipt: unexpected trailing JSON token")
	} else if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: trailing data: %w", err)
	}

	if err := r.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return r, nil
}
