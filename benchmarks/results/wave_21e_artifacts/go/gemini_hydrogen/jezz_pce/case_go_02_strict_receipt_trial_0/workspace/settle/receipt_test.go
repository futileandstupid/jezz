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
			name:    "unknown_field",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":25,"extra":1}`,
		},
		{
			name:    "trailing_object",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":25}{"tx_id":"tx2"}`,
		},
		{
			name:    "trailing_scalar",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":25} 123`,
		},
		{
			name:    "empty_tx_id",
			payload: `{"tx_id":"","account_id":"acc1","amount_cents":100,"fee_bps":25}`,
		},
		{
			name:    "empty_account_id",
			payload: `{"tx_id":"tx1","account_id":"","amount_cents":100,"fee_bps":25}`,
		},
		{
			name:    "tx_id_too_long",
			payload: `{"tx_id":"` + longID + `","account_id":"acc1","amount_cents":100,"fee_bps":25}`,
		},
		{
			name:    "account_id_too_long",
			payload: `{"tx_id":"tx1","account_id":"` + longID + `","amount_cents":100,"fee_bps":25}`,
		},
		{
			name:    "zero_amount",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":0,"fee_bps":25}`,
		},
		{
			name:    "negative_amount",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":-50,"fee_bps":25}`,
		},
		{
			name:    "negative_fee_bps",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":-1}`,
		},
		{
			name:    "fee_bps_above_max",
			payload: `{"tx_id":"tx1","account_id":"acc1","amount_cents":100,"fee_bps":10001}`,
		},
		{
			name:    "empty_payload",
			payload: "",
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err == nil {
			t.Fatalf("%s: expected error, got %+v", tc.name, got)
		}
	}
}

func TestValidSettlementNetCents(t *testing.T) {
	maxID := strings.Repeat("x", 128)
	cases := []struct {
		name        string
		payload     string
		txID        string
		accountID   string
		amountCents int64
		feeBps      int64
		wantNet     int64
	}{
		{
			name:        "standard_fee",
			payload:     `{"tx_id":"tx_100","account_id":"acct_1","amount_cents":10000,"fee_bps":250}`,
			txID:        "tx_100",
			accountID:   "acct_1",
			amountCents: 10000,
			feeBps:      250,
			wantNet:     9750,
		},
		{
			name:        "zero_fee",
			payload:     `{"tx_id":"tx_101","account_id":"acct_2","amount_cents":5000,"fee_bps":0}`,
			txID:        "tx_101",
			accountID:   "acct_2",
			amountCents: 5000,
			feeBps:      0,
			wantNet:     5000,
		},
		{
			name:        "full_fee_bps",
			payload:     `{"tx_id":"tx_102","account_id":"acct_3","amount_cents":1234,"fee_bps":10000}`,
			txID:        "tx_102",
			accountID:   "acct_3",
			amountCents: 1234,
			feeBps:      10000,
			wantNet:     0,
		},
		{
			name:        "integer_division_truncation",
			payload:     `{"tx_id":"tx_103","account_id":"acct_4","amount_cents":101,"fee_bps":50}`,
			txID:        "tx_103",
			accountID:   "acct_4",
			amountCents: 101,
			feeBps:      50,
			wantNet:     101,
		},
		{
			name:        "max_length_ids",
			payload:     `{"tx_id":"` + maxID + `","account_id":"` + maxID + `","amount_cents":20000,"fee_bps":125}`,
			txID:        maxID,
			accountID:   maxID,
			amountCents: 20000,
			feeBps:      125,
			wantNet:     19750,
		},
	}

	for _, tc := range cases {
		got, err := DecodeSettlement([]byte(tc.payload))
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		if got.TxID != tc.txID || got.AccountID != tc.accountID || got.AmountCents != tc.amountCents || got.FeeBps != tc.feeBps {
			t.Fatalf("%s: decoded mismatch: got %+v", tc.name, got)
		}
		if net := got.NetCents(); net != tc.wantNet {
			t.Fatalf("%s: NetCents() = %d, want %d", tc.name, net, tc.wantNet)
		}
	}
}
