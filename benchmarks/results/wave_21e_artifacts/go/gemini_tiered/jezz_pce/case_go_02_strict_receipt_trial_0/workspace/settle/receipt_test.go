package settle

import (
	"strings"
	"testing"
)

type invalidSettlementCase struct {
	name    string
	payload []byte
}

type validSettlementCase struct {
	name        string
	payload     []byte
	wantTxID    string
	wantAccount string
	wantAmount  int64
	wantFeeBps  int64
	wantNet     int64
}

func TestStrictSettlementRejectsUnknownFields(t *testing.T) {
	longID := strings.Repeat("a", 129)
	cases := []invalidSettlementCase{
		{name: "unknown_field", payload: []byte(`{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":25,"extra":1}`)},
		{name: "trailing_token", payload: []byte(`{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":25}{"extra":1}`)},
		{name: "trailing_scalar", payload: []byte(`{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":25} 123`)},
		{name: "empty_tx_id", payload: []byte(`{"tx_id":"","account_id":"acc1","amount_cents":1000,"fee_bps":25}`)},
		{name: "empty_account_id", payload: []byte(`{"tx_id":"tx1","account_id":"","amount_cents":1000,"fee_bps":25}`)},
		{name: "long_tx_id", payload: []byte(`{"tx_id":"` + longID + `","account_id":"acc1","amount_cents":1000,"fee_bps":25}`)},
		{name: "long_account_id", payload: []byte(`{"tx_id":"tx1","account_id":"` + longID + `","amount_cents":1000,"fee_bps":25}`)},
		{name: "zero_amount", payload: []byte(`{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":25}`)},
		{name: "negative_amount", payload: []byte(`{"tx_id":"tx1","account_id":"acc1","amount_cents":-500,"fee_bps":25}`)},
		{name: "negative_fee_bps", payload: []byte(`{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":-1}`)},
		{name: "excess_fee_bps", payload: []byte(`{"tx_id":"tx1","account_id":"acc1","amount_cents":1000,"fee_bps":10001}`)},
		{name: "empty_payload", payload: []byte(``)},
	}
	for _, tc := range cases {
		if _, err := DecodeSettlement(tc.payload); err == nil {
			t.Fatalf("%s: expected DecodeSettlement error, got nil", tc.name)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	cases := []validSettlementCase{
		{
			name:        "standard_fee",
			payload:     []byte(`{"tx_id":"tx-001","account_id":"acct-01","amount_cents":10000,"fee_bps":250}`),
			wantTxID:    "tx-001",
			wantAccount: "acct-01",
			wantAmount:  10000,
			wantFeeBps:  250,
			wantNet:     9750,
		},
		{
			name:        "zero_fee",
			payload:     []byte(`{"tx_id":"tx-002","account_id":"acct-02","amount_cents":500,"fee_bps":0}`),
			wantTxID:    "tx-002",
			wantAccount: "acct-02",
			wantAmount:  500,
			wantFeeBps:  0,
			wantNet:     500,
		},
		{
			name:        "full_fee_10000_bps",
			payload:     []byte(`{"tx_id":"tx-003","account_id":"acct-03","amount_cents":1234,"fee_bps":10000}`),
			wantTxID:    "tx-003",
			wantAccount: "acct-03",
			wantAmount:  1234,
			wantFeeBps:  10000,
			wantNet:     0,
		},
	}
	for _, tc := range cases {
		got, err := DecodeSettlement(tc.payload)
		if err != nil {
			t.Fatalf("%s: unexpected DecodeSettlement error: %v", tc.name, err)
		}
		if got.TxID != tc.wantTxID || got.AccountID != tc.wantAccount {
			t.Fatalf("%s: got ids (%q, %q), want (%q, %q)", tc.name, got.TxID, got.AccountID, tc.wantTxID, tc.wantAccount)
		}
		if got.AmountCents != tc.wantAmount || got.FeeBps != tc.wantFeeBps {
			t.Fatalf("%s: got amounts (%d, %d), want (%d, %d)", tc.name, got.AmountCents, got.FeeBps, tc.wantAmount, tc.wantFeeBps)
		}
		if got.NetCents() != tc.wantNet {
			t.Fatalf("%s: got NetCents %d, want %d", tc.name, got.NetCents(), tc.wantNet)
		}
	}
}
