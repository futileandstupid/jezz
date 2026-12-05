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
			name:    "unknown_key",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":100,"extra":1}`,
		},
		{
			name:    "trailing_json_object",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":100}{"tx_id":"tx2"}`,
		},
		{
			name:    "trailing_token",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":100} extra`,
		},
		{
			name:    "empty_tx_id",
			payload: `{"tx_id":"","account_id":"acc1","amount_cents":1000,"fee_bps":100}`,
		},
		{
			name:    "empty_account_id",
			payload: `{"tx_id":"tx1","account_id":"","amount_cents":1000,"fee_bps":100}`,
		},
		{
			name:    "too_long_tx_id",
			payload: `{"tx_id":"` + tooLongID + `","account_id":"acc1","amount_cents":1000,"fee_bps":100}`,
		},
		{
			name:    "zero_amount_cents",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":100}`,
		},
		{
			name:    "negative_amount_cents",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":-10,"fee_bps":100}`,
		},
		{
			name:    "negative_fee_bps",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":-1}`,
		},
		{
			name:    "fee_bps_above_max",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":10001}`,
		},
		{
			name:    "empty_payload",
			payload: "",
		},
	}

	for _, tc := range cases {
		_, err := DecodeSettlement([]byte(tc.payload))
		if err == nil {
			t.Fatalf("%s: expected DecodeSettlement to fail, got nil", tc.name)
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
			payload:       `{"tx_id":"tx-101","account_id":"acct-2","amount_cents":5000,"fee_bps":0}`,
			wantTxID:      "tx-101",
			wantAccountID: "acct-2",
			wantAmount:    5000,
			wantFeeBps:    0,
			wantNet:       5000,
		},
		{
			name:          "max_fee_100_percent",
			payload:       `{"tx_id":"tx-102","account_id":"acct-3","amount_cents":1234,"fee_bps":10000}`,
			wantTxID:      "tx-102",
			wantAccountID: "acct-3",
			wantAmount:    1234,
			wantFeeBps:    10000,
			wantNet:       0,
		},
		{
			name:          "integer_division_floor",
			payload:       `{"tx_id":"tx-103","account_id":"acct-4","amount_cents":999,"fee_bps":125}`,
			wantTxID:      "tx-103",
			wantAccountID: "acct-4",
			wantAmount:    999,
			wantFeeBps:    125,
			wantNet:       987,
		},
	}

	for _, tc := range cases {
		rec, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if rec.TxID != tc.wantTxID || rec.AccountID != tc.wantAccountID {
			t.Fatalf("%s: got (%q, %q), want (%q, %q)", tc.name, rec.TxID, rec.AccountID, tc.wantTxID, tc.wantAccountID)
		}
		if rec.AmountCents != tc.wantAmount || rec.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: got amounts (%d, %d), want (%d, %d)", tc.name, rec.AmountCents, rec.FeeBps, tc.wantAmount, tc.wantFeeBps)
		}
		if gotNet := rec.NetCents(); gotNet != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, gotNet, tc.wantNet)
		}
	}
}
