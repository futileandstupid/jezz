package settle

import (
	"strings"
	"testing"
)

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	tooLongID := strings.Repeat("a", 129)
	cases := []struct {
		name    string
		payload string
	}{
		{
			name:    "unknown field",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25,"extra":"bad"}`,
		},
		{
			name:    "trailing json object",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25}{"extra":1}`,
		},
		{
			name:    "trailing token",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25} true`,
		},
		{
			name:    "empty tx_id",
			payload: `{"tx_id":"","account_id":"acc-1","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "too long tx_id",
			payload: `{"tx_id":"` + tooLongID + `","account_id":"acc-1","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "empty account_id",
			payload: `{"tx_id":"tx-1","account_id":"","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "too long account_id",
			payload: `{"tx_id":"tx-1","account_id":"` + tooLongID + `","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "zero amount_cents",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":0,"fee_bps":25}`,
		},
		{
			name:    "negative amount_cents",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":-50,"fee_bps":25}`,
		},
		{
			name:    "negative fee_bps",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":-1}`,
		},
		{
			name:    "excessive fee_bps",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":10001}`,
		},
		{
			name:    "empty payload",
			payload: "",
		},
	}

	for _, tc := range cases {
		_, err := DecodeSettlement([]byte(tc.payload))
		if err == nil {
			t.Fatalf("%s: expected error, got nil", tc.name)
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
			name:        "standard fee",
			payload:     `{"tx_id":"tx-100","account_id":"acc-42","amount_cents":10000,"fee_bps":250}`,
			wantTxID:    "tx-100",
			wantAccount: "acc-42",
			wantAmount:  10000,
			wantFeeBps:  250,
			wantNet:     9750,
		},
		{
			name:        "zero fee",
			payload:     `{"tx_id":"tx-101","account_id":"acc-43","amount_cents":500,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccount: "acc-43",
			wantAmount:  500,
			wantFeeBps:  0,
			wantNet:     500,
		},
		{
			name:        "max fee 10000 bps",
			payload:     `{"tx_id":"tx-102","account_id":"acc-44","amount_cents":1234,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccount: "acc-44",
			wantAmount:  1234,
			wantFeeBps:  10000,
			wantNet:     0,
		},
		{
			name:        "trailing whitespace only",
			payload:     "  {\"tx_id\":\"tx-103\",\"account_id\":\"acc-45\",\"amount_cents\":999,\"fee_bps\":100} \n\t ",
			wantTxID:    "tx-103",
			wantAccount: "acc-45",
			wantAmount:  999,
			wantFeeBps:  100,
			wantNet:     990,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount || got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: decoded struct mismatch: got %+v", tc.name, got)
		}
		if net := got.NetCents(); net != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, net, tc.wantNet)
		}
	}
}
