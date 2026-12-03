package settle

import (
	"strings"
	"testing"
)

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	longID := strings.Repeat("a", 129)
	cases := []struct {
		name    string
		payload string
	}{
		{
			name:    "unknown_field",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":100,"extra":true}`,
		},
		{
			name:    "trailing_json_object",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":100}{"trailing":1}`,
		},
		{
			name:    "trailing_number",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":100} 42`,
		},
		{
			name:    "empty_tx_id",
			payload: `{"tx_id":"","account_id":"acc-1","amount_cents":1000,"fee_bps":100}`,
		},
		{
			name:    "empty_account_id",
			payload: `{"tx_id":"tx-1","account_id":"","amount_cents":1000,"fee_bps":100}`,
		},
		{
			name:    "tx_id_too_long",
			payload: `{"tx_id":"` + longID + `","account_id":"acc-1","amount_cents":1000,"fee_bps":100}`,
		},
		{
			name:    "account_id_too_long",
			payload: `{"tx_id":"tx-1","account_id":"` + longID + `","amount_cents":1000,"fee_bps":100}`,
		},
		{
			name:    "zero_amount_cents",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":0,"fee_bps":100}`,
		},
		{
			name:    "negative_amount_cents",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":-500,"fee_bps":100}`,
		},
		{
			name:    "negative_fee_bps",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":-1}`,
		},
		{
			name:    "excessive_fee_bps",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":10001}`,
		},
		{
			name:    "empty_payload",
			payload: ``,
		},
	}

	for _, tc := range cases {
		receipt, err := DecodeSettlement([]byte(tc.payload))
		if err == nil {
			t.Fatalf("%s: expected error, got receipt %+v", tc.name, receipt)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	cases := []struct {
		name        string
		payload     string
		wantTxID    string
		wantAccID   string
		wantAmount  int64
		wantFeeBps  int64
		wantNetCent int64
	}{
		{
			name:        "standard_fee",
			payload:     `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`,
			wantTxID:    "tx-100",
			wantAccID:   "acct-42",
			wantAmount:  10000,
			wantFeeBps:  250,
			wantNetCent: 9750,
		},
		{
			name:        "zero_fee",
			payload:     `{"tx_id":"tx-101","account_id":"acct-43","amount_cents":12345,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccID:   "acct-43",
			wantAmount:  12345,
			wantFeeBps:  0,
			wantNetCent: 12345,
		},
		{
			name:        "full_fee",
			payload:     `{"tx_id":"tx-102","account_id":"acct-44","amount_cents":5000,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccID:   "acct-44",
			wantAmount:  5000,
			wantFeeBps:  10000,
			wantNetCent: 0,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected decode error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccID {
			t.Fatalf("%s: got ids (%q, %q), want (%q, %q)", tc.name, got.TxID, got.AccountID, tc.wantTxID, tc.wantAccID)
		}
		if got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: got amounts (%d, %d), want (%d, %d)", tc.name, got.AmountCents, got.FeeBps, tc.wantAmount, tc.wantFeeBps)
		}
		if gotNet := got.NetCents(); gotNet != tc.wantNetCent {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, gotNet, tc.wantNetCent)
		}
	}
}
