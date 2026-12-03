package settle

import "testing"

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	cases := []struct {
		name string
		raw  string
	}{
		{name: "unknown_key", raw: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":250,"extra":1}`},
		{name: "trailing_token", raw: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":250}{"extra":1}`},
		{name: "empty_tx_id", raw: `{"tx_id":"","account_id":"acc-1","amount_cents":1000,"fee_bps":250}`},
		{name: "empty_account_id", raw: `{"tx_id":"tx-1","account_id":"","amount_cents":1000,"fee_bps":250}`},
		{name: "zero_amount", raw: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":0,"fee_bps":250}`},
		{name: "negative_amount", raw: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":-50,"fee_bps":250}`},
		{name: "negative_fee", raw: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":-1}`},
		{name: "excessive_fee", raw: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":10001}`},
	}

	for _, tc := range cases {
		if _, err := DecodeSettlement([]byte(tc.raw)); err == nil {
			t.Fatalf("case %s: expected error from DecodeSettlement, got nil", tc.name)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	cases := []struct {
		name        string
		raw         string
		wantTxID    string
		wantAccount string
		wantAmount  int64
		wantFeeBps  int64
		wantNet     int64
	}{
		{
			name:        "standard_fee",
			raw:         `{"tx_id":"tx-100","account_id":"acc-200","amount_cents":10000,"fee_bps":250}`,
			wantTxID:    "tx-100",
			wantAccount: "acc-200",
			wantAmount:  10000,
			wantFeeBps:  250,
			wantNet:     9750,
		},
		{
			name:        "zero_fee",
			raw:         `{"tx_id":"tx-101","account_id":"acc-201","amount_cents":500,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccount: "acc-201",
			wantAmount:  500,
			wantFeeBps:  0,
			wantNet:     500,
		},
		{
			name:        "full_fee_bps",
			raw:         `{"tx_id":"tx-102","account_id":"acc-202","amount_cents":4200,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccount: "acc-202",
			wantAmount:  4200,
			wantFeeBps:  10000,
			wantNet:     0,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.raw))
		if err != nil {
			t.Fatalf("case %s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount {
			t.Fatalf("case %s: unexpected IDs got (%q, %q)", tc.name, got.TxID, got.AccountID)
		}
		if got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("case %s: unexpected amounts got (%d, %d)", tc.name, got.AmountCents, got.FeeBps)
		}
		if got.NetCents() != tc.wantNet {
			t.Fatalf("case %s: NetCents() = %d, want %d", tc.name, got.NetCents(), tc.wantNet)
		}
	}
}
