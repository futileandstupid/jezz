package settle

import "testing"

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	cases := []struct {
		name    string
		payload string
	}{
		{name: "unknown_key", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":250,"extra":1}`},
		{name: "trailing_token", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":250}{"extra":2}`},
		{name: "empty_tx_id", payload: `{"tx_id":"","account_id":"acc1","amount_cents":1000,"fee_bps":250}`},
		{name: "empty_account_id", payload: `{"tx_id":"tx1","account_id":"","amount_cents":1000,"fee_bps":250}`},
		{name: "zero_amount", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":250}`},
		{name: "negative_amount", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":-5,"fee_bps":250}`},
		{name: "negative_fee_bps", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":-1}`},
		{name: "excessive_fee_bps", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":10001}`},
		{name: "empty_payload", payload: ``},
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
		name    string
		payload string
		want    SettlementReceipt
		wantNet int64
	}{
		{
			name:    "standard_fee",
			payload: `{"tx_id":"tx_001","account_id":"acct_001","amount_cents":10000,"fee_bps":250}`,
			want:    SettlementReceipt{TxID: "tx_001", AccountID: "acct_001", AmountCents: 10000, FeeBps: 250},
			wantNet: 9750,
		},
		{
			name:    "zero_fee",
			payload: `{"tx_id":"tx_002","account_id":"acct_002","amount_cents":10000,"fee_bps":0}`,
			want:    SettlementReceipt{TxID: "tx_002", AccountID: "acct_002", AmountCents: 10000, FeeBps: 0},
			wantNet: 10000,
		},
		{
			name:    "max_fee",
			payload: `{"tx_id":"tx_003","account_id":"acct_003","amount_cents":10000,"fee_bps":10000}`,
			want:    SettlementReceipt{TxID: "tx_003", AccountID: "acct_003", AmountCents: 10000, FeeBps: 10000},
			wantNet: 0,
		},
		{
			name:    "integer_truncation",
			payload: `{"tx_id":"tx_004","account_id":"acct_004","amount_cents":12345,"fee_bps":123}`,
			want:    SettlementReceipt{TxID: "tx_004", AccountID: "acct_004", AmountCents: 12345, FeeBps: 123},
			wantNet: 12194,
		},
	}
	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got != tc.want {
			t.Fatalf("%s: got %+v, want %+v", tc.name, got, tc.want)
		}
		if net := got.NetCents(); net != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, net, tc.wantNet)
		}
	}
}
