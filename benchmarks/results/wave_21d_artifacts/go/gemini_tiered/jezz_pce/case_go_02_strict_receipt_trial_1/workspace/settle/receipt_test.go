package settle

import "testing"

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	invalidPayloads := []struct {
		name string
		raw  string
	}{
		{name: "unknown_key", raw: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":250,"extra":true}`},
		{name: "trailing_json_value", raw: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":250}{"extra":1}`},
		{name: "trailing_scalar", raw: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":250} 42`},
		{name: "empty_tx_id", raw: `{"tx_id":"","account_id":"acc1","amount_cents":1000,"fee_bps":250}`},
		{name: "empty_account_id", raw: `{"tx_id":"tx1","account_id":"","amount_cents":1000,"fee_bps":250}`},
		{name: "zero_amount", raw: `{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":250}`},
		{name: "negative_amount", raw: `{"tx_id":"tx1","account_id":"acc1","amount_cents":-500,"fee_bps":250}`},
		{name: "negative_fee_bps", raw: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":-1}`},
		{name: "excess_fee_bps", raw: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":10001}`},
		{name: "empty_payload", raw: ``},
	}

	for _, tc := range invalidPayloads {
		if _, err := DecodeSettlement([]byte(tc.raw)); err == nil {
			t.Fatalf("case %s: expected error for invalid payload, got nil", tc.name)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	validPayloads := []struct {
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
			raw:         `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250}`,
			wantTxID:    "tx-100",
			wantAccount: "acct-1",
			wantAmount:  10000,
			wantFeeBps:  250,
			wantNet:     9750,
		},
		{
			name:        "zero_fee",
			raw:         `{"tx_id":"tx-101","account_id":"acct-2","amount_cents":500,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccount: "acct-2",
			wantAmount:  500,
			wantFeeBps:  0,
			wantNet:     500,
		},
		{
			name:        "max_fee_10000_bps",
			raw:         `{"tx_id":"tx-102","account_id":"acct-3","amount_cents":1234,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccount: "acct-3",
			wantAmount:  1234,
			wantFeeBps:  10000,
			wantNet:     0,
		},
	}

	for _, tc := range validPayloads {
		got, err := DecodeSettlement([]byte(tc.raw))
		if err != nil {
			t.Fatalf("case %s: unexpected decode error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount || got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("case %s: decoded struct mismatch: got %+v", tc.name, got)
		}
		if got.NetCents() != tc.wantNet {
			t.Fatalf("case %s: NetCents() = %d, want %d", tc.name, got.NetCents(), tc.wantNet)
		}
	}
}
