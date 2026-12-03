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
	maxFeeBps          = 10_000
	bpsDenominator     = 10_000
)

// SettlementReceipt represents a single financial settlement instruction.
type SettlementReceipt struct {
	TxID        string `json:"tx_id"`
	AccountID   string `json:"account_id"`
	AmountCents int64  `json:"amount_cents"`
	FeeBps      int64  `json:"fee_bps"`
}

// Validate verifies that all SettlementReceipt fields satisfy domain constraints.
func (r SettlementReceipt) Validate() error {
	if len(r.TxID) == 0 || len(r.TxID) > maxIdentifierBytes {
		return fmt.Errorf("tx_id length must be between 1 and %d bytes, got %d", maxIdentifierBytes, len(r.TxID))
	}
	if len(r.AccountID) == 0 || len(r.AccountID) > maxIdentifierBytes {
		return fmt.Errorf("account_id length must be between 1 and %d bytes, got %d", maxIdentifierBytes, len(r.AccountID))
	}
	if r.AmountCents <= 0 {
		return fmt.Errorf("amount_cents must be positive, got %d", r.AmountCents)
	}
	if r.FeeBps < 0 || r.FeeBps > maxFeeBps {
		return fmt.Errorf("fee_bps must be between 0 and %d, got %d", maxFeeBps, r.FeeBps)
	}
	return nil
}

// NetCents computes the exact net settlement payout in cents using integer arithmetic.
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
		return SettlementReceipt{}, fmt.Errorf("decode settlement: %w", err)
	}

	tok, err := dec.Token()
	if err == nil {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: unexpected trailing JSON token %v", tok)
	}
	if !errors.Is(err, io.EOF) {
		return SettlementReceipt{}, fmt.Errorf("decode settlement: invalid trailing data: %w", err)
	}

	if err := receipt.Validate(); err != nil {
		return SettlementReceipt{}, err
	}

	return receipt, nil
}
