package settle

import "testing"

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	cases := []struct {
		name string
		raw  string
	}{
		{name: "unknown_key", raw: `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":1000,"fee_bps":25,"extra":1}`},
		{name: "trailing_token", raw: `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":1000,"fee_bps":25}{"extra":true}`},
		{name: "empty_tx_id", raw: `{"tx_id":"","account_id":"acct-1","amount_cents":1000,"fee_bps":25}`},
		{name: "empty_account_id", raw: `{"tx_id":"tx-1","account_id":"","amount_cents":1000,"fee_bps":25}`},
		{name: "zero_amount", raw: `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":0,"fee_bps":25}`},
		{name: "negative_amount", raw: `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":-10,"fee_bps":25}`},
		{name: "negative_fee_bps", raw: `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":1000,"fee_bps":-1}`},
		{name: "excessive_fee_bps", raw: `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":1000,"fee_bps":10001}`},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := DecodeSettlement([]byte(tc.raw)); err == nil {
				t.Fatalf("expected error for %s, got nil", tc.name)
			}
		})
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
			raw:         `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":25000,"fee_bps":150}`,
			wantTxID:    "tx-100",
			wantAccount: "acct-42",
			wantAmount:  25000,
			wantFeeBps:  150,
			wantNet:     24625,
		},
		{
			name:        "zero_fee",
			raw:         `{"tx_id":"tx-101","account_id":"acct-43","amount_cents":500,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccount: "acct-43",
			wantAmount:  500,
			wantFeeBps:  0,
			wantNet:     500,
		},
		{
			name:        "full_fee",
			raw:         `{"tx_id":"tx-102","account_id":"acct-44","amount_cents":1234,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccount: "acct-44",
			wantAmount:  1234,
			wantFeeBps:  10000,
			wantNet:     0,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.raw))
			if err != nil {
				t.Fatalf("unexpected decode error for %s: %v", tc.name, err)
			}
			if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount || got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
				t.Fatalf("unexpected decoded receipt for %s: %+v", tc.name, got)
			}
			if got.NetCents() != tc.wantNet {
				t.Fatalf("NetCents() = %d, want %d", got.NetCents(), tc.wantNet)
			}
		})
	}
}
