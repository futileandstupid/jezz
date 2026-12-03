package settle

import (
	"strings"
	"testing"
)

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	tooLong := strings.Repeat("a", 129)
	cases := []struct {
		name    string
		payload string
	}{
		{name: "unknown_key", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":10,"extra":1}`},
		{name: "trailing_object", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":10}{"extra":1}`},
		{name: "trailing_number", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":10} 42`},
		{name: "empty_tx_id", payload: `{"tx_id":"","account_id":"acc1","amount_cents":100,"fee_bps":10}`},
		{name: "long_tx_id", payload: `{"tx_id":"` + tooLong + `","account_id":"acc1","amount_cents":100,"fee_bps":10}`},
		{name: "empty_account_id", payload: `{"tx_id":"tx1","account_id":"","amount_cents":100,"fee_bps":10}`},
		{name: "long_account_id", payload: `{"tx_id":"tx1","account_id":"` + tooLong + `","amount_cents":100,"fee_bps":10}`},
		{name: "zero_amount", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":10}`},
		{name: "negative_amount", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":-100,"fee_bps":10}`},
		{name: "negative_fee_bps", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":-1}`},
		{name: "fee_bps_above_max", payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":10001}`},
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
			payload:       `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250}`,
			wantTxID:      "tx-100",
			wantAccountID: "acct-1",
			wantAmount:    10000,
			wantFeeBps:    250,
			wantNet:       9750,
		},
		{
			name:          "zero_fee",
			payload:       `{"tx_id":"tx-101","account_id":"acct-2","amount_cents":500,"fee_bps":0}`,
			wantTxID:      "tx-101",
			wantAccountID: "acct-2",
			wantAmount:    500,
			wantFeeBps:    0,
			wantNet:       500,
		},
		{
			name:          "full_fee_bps",
			payload:       `{"tx_id":"tx-102","account_id":"acct-3","amount_cents":1234,"fee_bps":10000}`,
			wantTxID:      "tx-102",
			wantAccountID: "acct-3",
			wantAmount:    1234,
			wantFeeBps:    10000,
			wantNet:       0,
		},
		{
			name:          "integer_truncation",
			payload:       `{"tx_id":"tx-103","account_id":"acct-4","amount_cents":1000,"fee_bps":33}`,
			wantTxID:      "tx-103",
			wantAccountID: "acct-4",
			wantAmount:    1000,
			wantFeeBps:    33,
			wantNet:       997,
		},
	}
	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccountID || got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: decoded mismatch: got %+v", tc.name, got)
		}
		if got.NetCents() != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, got.NetCents(), tc.wantNet)
		}
	}
}
