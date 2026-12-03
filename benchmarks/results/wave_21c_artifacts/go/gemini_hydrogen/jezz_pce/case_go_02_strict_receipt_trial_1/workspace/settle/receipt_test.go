package settle

import "testing"

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	cases := []struct {
		name    string
		payload string
	}{
		{
			name:    "unknown_key",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":25,"extra":1}`,
		},
		{
			name:    "trailing_json_value",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":25}{"tx_id":"tx2"}`,
		},
		{
			name:    "empty_tx_id",
			payload: `{"tx_id":"","account_id":"acc1","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "empty_account_id",
			payload: `{"tx_id":"tx1","account_id":"","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "zero_amount_cents",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":25}`,
		},
		{
			name:    "negative_amount_cents",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":-100,"fee_bps":25}`,
		},
		{
			name:    "negative_fee_bps",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":-1}`,
		},
		{
			name:    "excessive_fee_bps",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":10001}`,
		},
		{
			name:    "empty_payload",
			payload: "",
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err == nil {
			t.Fatalf("%s: expected error, got %+v", tc.name, got)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	cases := []struct {
		name        string
		payload     string
		wantTxID    string
		wantAcctID  string
		wantAmount  int64
		wantFeeBps  int64
		wantNet     int64
	}{
		{
			name:       "standard_fee",
			payload:    `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`,
			wantTxID:   "tx-001",
			wantAcctID: "acct-42",
			wantAmount: 10000,
			wantFeeBps: 250,
			wantNet:    9750,
		},
		{
			name:       "zero_fee",
			payload:    `{"tx_id":"tx-002","account_id":"acct-43","amount_cents":500,"fee_bps":0}`,
			wantTxID:   "tx-002",
			wantAcctID: "acct-43",
			wantAmount: 500,
			wantFeeBps: 0,
			wantNet:    500,
		},
		{
			name:       "max_fee",
			payload:    `{"tx_id":"tx-003","account_id":"acct-44","amount_cents":12345,"fee_bps":10000}`,
			wantTxID:   "tx-003",
			wantAcctID: "acct-44",
			wantAmount: 12345,
			wantFeeBps: 10000,
			wantNet:    0,
		},
		{
			name:       "truncated_fee",
			payload:    `{"tx_id":"tx-004","account_id":"acct-45","amount_cents":100,"fee_bps":33}`,
			wantTxID:   "tx-004",
			wantAcctID: "acct-45",
			wantAmount: 100,
			wantFeeBps: 33,
			wantNet:    100,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAcctID || got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: got %+v, want tx=%s acct=%s amount=%d fee=%d", tc.name, got, tc.wantTxID, tc.wantAcctID, tc.wantAmount, tc.wantFeeBps)
		}
		if got.NetCents() != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, got.NetCents(), tc.wantNet)
		}
	}
}
