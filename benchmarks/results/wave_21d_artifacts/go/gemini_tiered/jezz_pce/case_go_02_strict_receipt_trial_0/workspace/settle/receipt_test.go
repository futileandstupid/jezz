package settle

import (
	"strings"
	"testing"
)

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	tooLongID := strings.Repeat("a", MaxIDLen+1)
	cases := []struct {
		name    string
		payload string
	}{
		{name: "unknown_field", payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25,"extra":1}`},
		{name: "trailing_object", payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25}{"extra":1}`},
		{name: "trailing_number", payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":25} 42`},
		{name: "empty_tx_id", payload: `{"tx_id":"","account_id":"acc-1","amount_cents":1000,"fee_bps":25}`},
		{name: "oversized_tx_id", payload: `{"tx_id":"` + tooLongID + `","account_id":"acc-1","amount_cents":1000,"fee_bps":25}`},
		{name: "empty_account_id", payload: `{"tx_id":"tx-1","account_id":"","amount_cents":1000,"fee_bps":25}`},
		{name: "oversized_account_id", payload: `{"tx_id":"tx-1","account_id":"` + tooLongID + `","amount_cents":1000,"fee_bps":25}`},
		{name: "zero_amount", payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":0,"fee_bps":25}`},
		{name: "negative_amount", payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":-50,"fee_bps":25}`},
		{name: "negative_fee_bps", payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":-1}`},
		{name: "excessive_fee_bps", payload: `{"tx_id":"tx-1","account_id":"acc-1","amount_cents":1000,"fee_bps":10001}`},
		{name: "empty_payload", payload: ""},
	}
	for _, tc := range cases {
		if _, err := DecodeSettlement([]byte(tc.payload)); err == nil {
			t.Fatalf("%s: expected error from DecodeSettlement, got nil", tc.name)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	maxID := strings.Repeat("x", MaxIDLen)
	cases := []struct {
		name      string
		payload   string
		wantTxID  string
		wantAccID string
		wantAmt   int64
		wantFee   int64
		wantNet   int64
	}{
		{
			name:      "standard_fee",
			payload:   `{"tx_id":"tx-100","account_id":"acct-100","amount_cents":10000,"fee_bps":250}`,
			wantTxID:  "tx-100",
			wantAccID: "acct-100",
			wantAmt:   10000,
			wantFee:   250,
			wantNet:   9750,
		},
		{
			name:      "zero_fee",
			payload:   `{"tx_id":"tx-zero","account_id":"acct-zero","amount_cents":500,"fee_bps":0}`,
			wantTxID:  "tx-zero",
			wantAccID: "acct-zero",
			wantAmt:   500,
			wantFee:   0,
			wantNet:   500,
		},
		{
			name:      "max_fee",
			payload:   `{"tx_id":"tx-max","account_id":"acct-max","amount_cents":1234,"fee_bps":10000}`,
			wantTxID:  "tx-max",
			wantAccID: "acct-max",
			wantAmt:   1234,
			wantFee:   10000,
			wantNet:   0,
		},
		{
			name:      "max_len_ids_with_whitespace",
			payload:   `  {"tx_id":"` + maxID + `","account_id":"` + maxID + `","amount_cents":1,"fee_bps":1}  `,
			wantTxID:  maxID,
			wantAccID: maxID,
			wantAmt:   1,
			wantFee:   1,
			wantNet:   1,
		},
	}
	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccID || got.AmountCents != tc.wantAmt || got.FeeBps != tc.wantFee {
			t.Fatalf("%s: round-trip mismatch: got %+v", tc.name, got)
		}
		if gotNet := got.NetCents(); gotNet != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, gotNet, tc.wantNet)
		}
	}
}
