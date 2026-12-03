package settle

import (
	"strings"
	"testing"
)

func TestSettlementReceipt_Validate(t *testing.T) {
	tests := []struct {
		name    string
		receipt SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid receipt",
			receipt: SettlementReceipt{
				TxID:        "tx-123",
				AccountID:   "acct-456",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantErr: false,
		},
		{
			name: "boundary min ID lengths",
			receipt: SettlementReceipt{
				TxID:        "a",
				AccountID:   "b",
				AmountCents: 1,
				FeeBps:      0,
			},
			wantErr: false,
		},
		{
			name: "boundary max ID lengths and max fee",
			receipt: SettlementReceipt{
				TxID:        strings.Repeat("t", 128),
				AccountID:   strings.Repeat("a", 128),
				AmountCents: 5000,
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
				TxID:        strings.Repeat("t", 129),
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
				AccountID:   strings.Repeat("a", 129),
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
				AmountCents: -1,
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
			if (err != nil) != tc.wantErr {
				t.Fatalf("Validate() error = %v, wantErr %v", err, tc.wantErr)
			}
		})
	}
}

func TestSettlementReceipt_NetCents(t *testing.T) {
	tests := []struct {
		name    string
		receipt SettlementReceipt
		want    int64
	}{
		{
			name: "exact integer truncation",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 1005,
				FeeBps:      250,
			},
			want: 980,
		},
		{
			name: "zero fee bps",
			receipt: SettlementReceipt{
				TxID:        "tx-2",
				AccountID:   "acct-2",
				AmountCents: 5000,
				FeeBps:      0,
			},
			want: 5000,
		},
		{
			name: "full 10000 fee bps",
			receipt: SettlementReceipt{
				TxID:        "tx-3",
				AccountID:   "acct-3",
				AmountCents: 5000,
				FeeBps:      10_000,
			},
			want: 0,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := tc.receipt.NetCents()
			if got != tc.want {
				t.Fatalf("NetCents() = %d, want %d", got, tc.want)
			}
		})
	}
}

func TestDecodeSettlement(t *testing.T) {
	tests := []struct {
		name    string
		raw     []byte
		want    SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid json",
			raw:  []byte(`{"tx_id":"tx-1","account_id":"acc-1","amount_cents":2500,"fee_bps":100}`),
			want: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acc-1",
				AmountCents: 2500,
				FeeBps:      100,
			},
			wantErr: false,
		},
		{
			name: "valid json with surrounding whitespace",
			raw:  []byte("  \n\t{\"tx_id\":\"tx-2\",\"account_id\":\"acc-2\",\"amount_cents\":100,\"fee_bps\":0} \n"),
			want: SettlementReceipt{
				TxID:        "tx-2",
				AccountID:   "acc-2",
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: false,
		},
		{
			name:    "unknown json field",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acc-1","amount_cents":2500,"fee_bps":100,"extra":"bad"}`),
			wantErr: true,
		},
		{
			name:    "nil input",
			raw:     nil,
			wantErr: true,
		},
		{
			name:    "empty slice",
			raw:     []byte{},
			wantErr: true,
		},
		{
			name:    "whitespace only",
			raw:     []byte("   "),
			wantErr: true,
		},
		{
			name:    "malformed json",
			raw:     []byte(`{"tx_id":`),
			wantErr: true,
		},
		{
			name:    "trailing json object",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acc-1","amount_cents":2500,"fee_bps":100} {"extra":1}`),
			wantErr: true,
		},
		{
			name:    "trailing non-json text",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acc-1","amount_cents":2500,"fee_bps":100} garbage`),
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement(tc.raw)
			if (err != nil) != tc.wantErr {
				t.Fatalf("DecodeSettlement() error = %v, wantErr %v", err, tc.wantErr)
			}
			if !tc.wantErr && got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
		})
	}
}
