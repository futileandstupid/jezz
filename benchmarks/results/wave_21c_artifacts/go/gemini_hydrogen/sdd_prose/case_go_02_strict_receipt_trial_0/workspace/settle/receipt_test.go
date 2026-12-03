package settle

import (
	"strings"
	"testing"
)

func TestDecodeSettlement_Valid(t *testing.T) {
	tests := []struct {
		name    string
		raw     string
		want    SettlementReceipt
		wantNet int64
	}{
		{
			name: "standard receipt",
			raw:  `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`,
			want: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantNet: 9750,
		},
		{
			name: "trailing whitespace allowed",
			raw:  "  {\"tx_id\":\"tx-002\",\"account_id\":\"acct-99\",\"amount_cents\":5000,\"fee_bps\":0} \n\t ",
			want: SettlementReceipt{
				TxID:        "tx-002",
				AccountID:   "acct-99",
				AmountCents: 5000,
				FeeBps:      0,
			},
			wantNet: 5000,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.raw))
			if err != nil {
				t.Fatalf("DecodeSettlement() unexpected error: %v", err)
			}
			if got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
			if gotNet := got.NetCents(); gotNet != tc.wantNet {
				t.Fatalf("NetCents() = %d, want %d", gotNet, tc.wantNet)
			}
		})
	}
}

func TestDecodeSettlement_StrictErrors(t *testing.T) {
	tests := []struct {
		name string
		raw  string
	}{
		{
			name: "unknown field rejected",
			raw:  `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100,"extra":"bad"}`,
		},
		{
			name: "malformed json syntax",
			raw:  `{"tx_id":"tx-001",`,
		},
		{
			name: "empty input",
			raw:  "",
		},
		{
			name: "wrong field type float amount",
			raw:  `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000.5,"fee_bps":100}`,
		},
		{
			name: "wrong field type string fee",
			raw:  `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":"100"}`,
		},
		{
			name: "trailing json object token",
			raw:  `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} {}`,
		},
		{
			name: "trailing non-whitespace bytes",
			raw:  `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} trailing`,
		},
		{
			name: "post-decode validation failure",
			raw:  `{"tx_id":"","account_id":"acct-42","amount_cents":1000,"fee_bps":100}`,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.raw))
			if err == nil {
				t.Fatalf("DecodeSettlement() expected error, got nil (receipt: %+v)", got)
			}
			if got != (SettlementReceipt{}) {
				t.Fatalf("DecodeSettlement() expected zero-value receipt on error, got %+v", got)
			}
		})
	}
}

func TestSettlementReceipt_Validate(t *testing.T) {
	valid128 := strings.Repeat("a", 128)
	invalid129 := strings.Repeat("a", 129)

	tests := []struct {
		name    string
		receipt SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid minimum boundaries",
			receipt: SettlementReceipt{
				TxID:        "a",
				AccountID:   "b",
				AmountCents: 1,
				FeeBps:      0,
			},
			wantErr: false,
		},
		{
			name: "valid maximum boundaries",
			receipt: SettlementReceipt{
				TxID:        valid128,
				AccountID:   valid128,
				AmountCents: 1,
				FeeBps:      10_000,
			},
			wantErr: false,
		},
		{
			name: "empty tx_id",
			receipt: SettlementReceipt{
				TxID:        "",
				AccountID:   "acct-1",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "oversized tx_id",
			receipt: SettlementReceipt{
				TxID:        invalid129,
				AccountID:   "acct-1",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "empty account_id",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "oversized account_id",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   invalid129,
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "zero amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 0,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: -100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative fee_bps",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 100,
				FeeBps:      -1,
			},
			wantErr: true,
		},
		{
			name: "excessive fee_bps",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 100,
				FeeBps:      10_001,
			},
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			err := tc.receipt.Validate()
			if tc.wantErr && err == nil {
				t.Fatalf("Validate() expected error, got nil")
			}
			if !tc.wantErr && err != nil {
				t.Fatalf("Validate() unexpected error: %v", err)
			}
		})
	}
}

func TestSettlementReceipt_NetCents(t *testing.T) {
	tests := []struct {
		name        string
		amountCents int64
		feeBps      int64
		want        int64
	}{
		{
			name:        "exact integer truncation",
			amountCents: 101,
			feeBps:      250,
			want:        99,
		},
		{
			name:        "zero fee boundary",
			amountCents: 5000,
			feeBps:      0,
			want:        5000,
		},
		{
			name:        "full fee boundary",
			amountCents: 5000,
			feeBps:      10_000,
			want:        0,
		},
		{
			name:        "standard fee",
			amountCents: 10000,
			feeBps:      250,
			want:        9750,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			r := SettlementReceipt{
				TxID:        "tx-net",
				AccountID:   "acct-net",
				AmountCents: tc.amountCents,
				FeeBps:      tc.feeBps,
			}
			if got := r.NetCents(); got != tc.want {
				t.Fatalf("NetCents() = %d, want %d", got, tc.want)
			}
		})
	}
}
