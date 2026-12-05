package settle

import "testing"

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	cases := []struct {
		name    string
		payload string
	}{
		{
			name:    "unknown_key",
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
			name:    "fee_bps_above_max",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":10001}`,
		},
	}

	for _, tc := range cases {
		if _, err := DecodeSettlement([]byte(tc.payload)); err == nil {
			t.Fatalf("%s: expected error from DecodeSettlement, got nil", tc.name)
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
			payload:     `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":25000,"fee_bps":150}`,
			wantTxID:    "tx-100",
			wantAccount: "acct-42",
			wantAmount:  25000,
			wantFeeBps:  150,
			wantNet:     24625,
		},
		{
			name:        "zero_fee",
			payload:     `{"tx_id":"tx-101","account_id":"acct-43","amount_cents":1234,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccount: "acct-43",
			wantAmount:  1234,
			wantFeeBps:  0,
			wantNet:     1234,
		},
		{
			name:        "full_fee_bps",
			payload:     `{"tx_id":"tx-102","account_id":"acct-44","amount_cents":500,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccount: "acct-44",
			wantAmount:  500,
			wantFeeBps:  10000,
			wantNet:     0,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount {
			t.Fatalf("%s: unexpected IDs: got (%q, %q), want (%q, %q)", tc.name, got.TxID, got.AccountID, tc.wantTxID, tc.wantAccount)
		}
		if got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: unexpected amounts: got (%d, %d), want (%d, %d)", tc.name, got.AmountCents, got.FeeBps, tc.wantAmount, tc.wantFeeBps)
		}
		if net := got.NetCents(); net != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, net, tc.wantNet)
		}
	}
}
