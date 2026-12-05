package settle

import "testing"

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	cases := []struct {
		name    string
		payload string
	}{
		{name: "unknown_key", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":50,"extra":1}`},
		{name: "trailing_object", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":50}{"tx_id":"tx2"}`},
		{name: "trailing_number", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":50} 123`},
		{name: "empty_tx_id", payload: `{"tx_id":"","account_id":"acc1","amount_cents":1000,"fee_bps":50}`},
		{name: "empty_account_id", payload: `{"tx_id":"tx1","account_id":"","amount_cents":1000,"fee_bps":50}`},
		{name: "zero_amount", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":50}`},
		{name: "negative_amount", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":-100,"fee_bps":50}`},
		{name: "negative_fee_bps", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":-1}`},
		{name: "fee_bps_over_max", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":10001}`},
		{name: "empty_payload", payload: ``},
		{name: "malformed_json", payload: `{`},
	}
	for _, tc := range cases {
		if _, err := DecodeSettlement([]byte(tc.payload)); err == nil {
			t.Fatalf("%s: expected error for invalid payload, got nil", tc.name)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	cases := []struct {
		name          string
		payload       string
		wantTxID      string
		wantAccountID string
		wantAmount    int64
		wantFeeBps    int64
		wantNet       int64
	}{
		{
			name:          "standard_fee",
			payload:       `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`,
			wantTxID:      "tx-100",
			wantAccountID: "acct-42",
			wantAmount:    10000,
			wantFeeBps:    250,
			wantNet:       9750,
		},
		{
			name:          "zero_fee_boundary",
			payload:       `{"tx_id":"tx-0","account_id":"acct-0","amount_cents":500,"fee_bps":0}`,
			wantTxID:      "tx-0",
			wantAccountID: "acct-0",
			wantAmount:    500,
			wantFeeBps:    0,
			wantNet:       500,
		},
		{
			name:          "max_fee_boundary",
			payload:       `{"tx_id":"tx-max","account_id":"acct-max","amount_cents":500,"fee_bps":10000}`,
			wantTxID:      "tx-max",
			wantAccountID: "acct-max",
			wantAmount:    500,
			wantFeeBps:    10000,
			wantNet:       0,
		},
		{
			name:          "integer_division_truncation",
			payload:       `{"tx_id":"tx-trunc","account_id":"acct-trunc","amount_cents":101,"fee_bps":150}`,
			wantTxID:      "tx-trunc",
			wantAccountID: "acct-trunc",
			wantAmount:    101,
			wantFeeBps:    150,
			wantNet:       100,
		},
	}
	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccountID || got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: got %+v, want tx=%q acct=%q amount=%d fee=%d", tc.name, got, tc.wantTxID, tc.wantAccountID, tc.wantAmount, tc.wantFeeBps)
		}
		if net := got.NetCents(); net != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, net, tc.wantNet)
		}
	}
}
