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
	minFeeBps          = 0
	maxFeeBps          = 10_000
	bpsDenominator     = 10_000
)

// SettlementReceipt models a financial settlement receipt with exact integer-cent amounts.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate enforces identifier bounds, positive amount, and valid fee basis points.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 {
		return errors.New("tx_id must not be empty")
	}
	if len(r.TxID) > maxIdentifierBytes {
		return fmt.Errorf("tx_id exceeds %d bytes: got %d", maxIdentifierBytes, len(r.TxID))
	}
	if len(r.AccountID) == 0 {
		return errors.New("account_id must not be empty")
	}
	if len(r.AccountID) > maxIdentifierBytes {
		return fmt.Errorf("account_id exceeds %d bytes: got %d", maxIdentifierBytes, len(r.AccountID))
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("amount_cents must be positive: got %d", r.AmountCents)
	}
	if r.FeeBps < minFeeBps || r.FeeBps > maxFeeBps {
		return fmt.Errorf("fee_bps must be between %d and %d: got %d", minFeeBps, maxFeeBps, r.FeeBps)
	}
	return nil
}

// NetCents computes the net settlement amount in exact int64 cents.
func (r SettlementReceipt) NetCents() int64 {
	feeCents := (r.AmountCents * r.FeeBps) / bpsDenominator
	return r.AmountCents - feeCents
}

// DecodeSettlement strictly decodes a single JSON object into a validated SettlementReceipt.
func DecodeSettlement(raw []byte) (SettlementReceipt, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()

	var receipt SettlementReceipt
	if err := dec.Decode(&receipt); err != nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement receipt: %w", err)
	}

	var trailing any
	if err := dec.Decode(&trailing); err == nil {
		return SettlementReceipt{}, errors.New("unexpected trailing JSON token after settlement receipt")
	} else if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("unexpected trailing data after settlement receipt: %w", err)
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, fmt.Errorf("invalid settlement receipt: %w", err)
	}

	return receipt, nil
}
