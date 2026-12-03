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
			name:    "unknown_key",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25,"extra":"bad"}`,
		},
		{
			name:    "trailing_json_object",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25}{"extra":1}`,
		},
		{
			name:    "trailing_scalar",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25} 42`,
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
			name:    "tx_id_too_long",
			payload: `{"tx_id":"` + longID + `","account_id":"acc-1","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "account_id_too_long",
			payload: `{"tx_id":"tx-1","account_id":"` + longID + `","amount_cents":1000,"fee_bps":25}`,
		},
		{
			name:    "zero_amount",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":0,"fee_bps":25}`,
		},
		{
			name:    "negative_amount",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":-100,"fee_bps":25}`,
		},
		{
			name:    "negative_fee_bps",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":-1}`,
		},
		{
			name:    "fee_bps_exceeds_max",
			payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":10001}`,
		},
		{
			name:    "empty_payload",
			payload: ``,
		},
	}

	for _, tc := range cases {
		if _, err := DecodeSettlement([]byte(tc.payload)); err == nil {
			t.Fatalf("expected error for %s, got nil", tc.name)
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
			payload:     `{"tx_id":"tx-100","account_id":"acc-200","amount_cents":10000,"fee_bps":250}`,
			wantTxID:    "tx-100",
			wantAccount: "acc-200",
			wantAmount:  10000,
			wantFeeBps:  250,
			wantNet:     9750,
		},
		{
			name:        "zero_fee",
			payload:     `{"tx_id":"tx-101","account_id":"acc-201","amount_cents":1000,"fee_bps":0}`,
			wantTxID:    "tx-101",
			wantAccount: "acc-201",
			wantAmount:  1000,
			wantFeeBps:  0,
			wantNet:     1000,
		},
		{
			name:        "max_fee",
			payload:     `{"tx_id":"tx-102","account_id":"acc-202","amount_cents":5000,"fee_bps":10000}`,
			wantTxID:    "tx-102",
			wantAccount: "acc-202",
			wantAmount:  5000,
			wantFeeBps:  10000,
			wantNet:     0,
		},
		{
			name:        "fractional_truncation",
			payload:     `{"tx_id":"tx-103","account_id":"acc-203","amount_cents":12345,"fee_bps":123}`,
			wantTxID:    "tx-103",
			wantAccount: "acc-203",
			wantAmount:  12345,
			wantFeeBps:  123,
			wantNet:     12194,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected decode error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount {
			t.Fatalf("%s: got IDs (%q, %q), want (%q, %q)", tc.name, got.TxID, got.AccountID, tc.wantTxID, tc.wantAccount)
		}
		if got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: got amounts (%d, %d), want (%d, %d)", tc.name, got.AmountCents, got.FeeBps, tc.wantAmount, tc.wantFeeBps)
		}
		if net := got.NetCents(); net != tc.wantNet {
			t.Fatalf("%s: got NetCents %d, want %d", tc.name, net, tc.wantNet)
		}
	}
}
