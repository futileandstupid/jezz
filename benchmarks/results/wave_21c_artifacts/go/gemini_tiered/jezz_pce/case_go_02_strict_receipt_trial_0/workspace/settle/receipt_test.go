package settle

import (
	"strings"
	"testing"
)

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	tooLongID := strings.Repeat("a", MaxIDLen+1)
	cases := []struct {
		name    string
		payload string
	}{
		{
			name:    "unknown_field",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25,"extra":true}`,
		},
		{
			name:    "trailing_token",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25}{"extra":1}`,
		},
		{
			name:    "empty_tx_id",
			payload: `{"tx_id":"","account_id":"acc-1","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "empty_account_id",
			payload: `{"tx_id":"tx-1","account_id":"","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "too_long_tx_id",
			payload: `{"tx_id":"` + tooLongID + `","account_id":"acc-1","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "zero_amount",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":0,"fee_bps":25}`,
		},
		{
			name:    "negative_amount",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":-50,"fee_bps":25}`,
		},
		{
			name:    "negative_fee_bps",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":-1}`,
		},
		{
			name:    "excessive_fee_bps",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":10001}`,
		},
	}

	for _, tc := range cases {
		if _, err := DecodeSettlement([]byte(tc.payload)); err == nil {
			t.Fatalf("case %s: expected error, got nil", tc.name)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	cases := []struct {
		name        string
		payload     string
		wantTxID    string
		wantAccount string
		wantAmount  int64
		wantFeeBps  int64
		wantNet     int64
	}{
		{
			name:        "standard_fee",
			payload:     `{"tx_id":"tx-100","account_id":"acc-200","amount_cents":10000,"fee_bps":250}`,
			wantTxID:    "tx-100",
			wantAccount: "acc-200",
			wantAmount:  10000,
			wantFeeBps:  250,
			wantNet:     9750,
		},
		{
			name:        "zero_fee",
			payload:     `{"tx_id":"tx-101","account_id":"acc-201","amount_cents":500,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccount: "acc-201",
			wantAmount:  500,
			wantFeeBps:  0,
			wantNet:     500,
		},
		{
			name:        "full_fee_bps",
			payload:     `{"tx_id":"tx-102","account_id":"acc-202","amount_cents":12345,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccount: "acc-202",
			wantAmount:  12345,
			wantFeeBps:  10000,
			wantNet:     0,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("case %s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount {
			t.Fatalf("case %s: got ids (%q, %q), want (%q, %q)", tc.name, got.TxID, got.AccountID, tc.wantTxID, tc.wantAccount)
		}
		if got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("case %s: got amounts (%d, %d), want (%d, %d)", tc.name, got.AmountCents, got.FeeBps, tc.wantAmount, tc.wantFeeBps)
		}
		if got.NetCents() != tc.wantNet {
			t.Fatalf("case %s: got NetCents()=%d, want %d", tc.name, got.NetCents(), tc.wantNet)
		}
	}
}
