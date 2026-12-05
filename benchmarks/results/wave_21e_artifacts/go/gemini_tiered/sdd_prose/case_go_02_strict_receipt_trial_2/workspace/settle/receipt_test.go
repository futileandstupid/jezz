package settle

import (
	"strings"
	"testing"
)

func TestSettlementReceiptValidate(t *testing.T) {
	tests := []struct {
		name    string
		receipt SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid standard receipt",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_123",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantErr: false,
		},
		{
			name: "boundary minimum lengths and fee 0",
			receipt: SettlementReceipt{
				TxID:        "a",
				AccountID:   "b",
				AmountCents: 1,
				FeeBps:      0,
			},
			wantErr: false,
		},
		{
			name: "boundary maximum lengths and fee 10000",
			receipt: SettlementReceipt{
				TxID:        strings.Repeat("x", 128),
				AccountID:   strings.Repeat("y", 128),
				AmountCents: 1,
				FeeBps:      10_000,
			},
			wantErr: false,
		},
		{
			name: "empty tx_id",
			receipt: SettlementReceipt{
				TxID:        "",
				AccountID:   "acct_123",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "oversized tx_id",
			receipt: SettlementReceipt{
				TxID:        strings.Repeat("x", 129),
				AccountID:   "acct_123",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "empty account_id",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "oversized account_id",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   strings.Repeat("y", 129),
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "zero amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_123",
				AmountCents: 0,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_123",
				AmountCents: -500,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative fee_bps",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_123",
				AmountCents: 100,
				FeeBps:      -1,
			},
			wantErr: true,
		},
		{
			name: "fee_bps above 10000",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_123",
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
				t.Fatalf("Validate() error = %v, wantErr = %v", err, tc.wantErr)
			}
		})
	}
}

func TestSettlementReceiptNetCents(t *testing.T) {
	tests := []struct {
		name    string
		receipt SettlementReceipt
		want    int64
	}{
		{
			name: "standard fee",
			receipt: SettlementReceipt{
				TxID:        "tx_1",
				AccountID:   "acct_1",
				AmountCents: 10000,
				FeeBps:      250,
			},
			want: 9750,
		},
		{
			name: "truncation toward zero",
			receipt: SettlementReceipt{
				TxID:        "tx_2",
				AccountID:   "acct_2",
				AmountCents: 101,
				FeeBps:      333,
			},
			want: 98,
		},
		{
			name: "zero fee",
			receipt: SettlementReceipt{
				TxID:        "tx_3",
				AccountID:   "acct_3",
				AmountCents: 12345,
				FeeBps:      0,
			},
			want: 12345,
		},
		{
			name: "full fee 10000 bps",
			receipt: SettlementReceipt{
				TxID:        "tx_4",
				AccountID:   "acct_4",
				AmountCents: 12345,
				FeeBps:      10_000,
			},
			want: 0,
		},
		{
			name: "small amount fee truncates to zero",
			receipt: SettlementReceipt{
				TxID:        "tx_5",
				AccountID:   "acct_5",
				AmountCents: 1,
				FeeBps:      9999,
			},
			want: 1,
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
			name: "valid json with surrounding whitespace",
			raw:  []byte("  {\"tx_id\":\"tx_1\",\"account_id\":\"acct_1\",\"amount_cents\":5000,\"fee_bps\":100}   \n"),
			want: SettlementReceipt{
				TxID:        "tx_1",
				AccountID:   "acct_1",
				AmountCents: 5000,
				FeeBps:      100,
			},
			wantErr: false,
		},
		{
			name:    "unknown json field",
			raw:     []byte(`{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":100,"extra":true}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing second json object",
			raw:     []byte(`{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":100} {"tx_id":"tx_2"}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing scalar",
			raw:     []byte(`{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":100} 123`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing garbage bytes",
			raw:     []byte(`{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":100} garbage`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "malformed json",
			raw:     []byte(`{"tx_id":"tx_1"`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "empty input",
			raw:     []byte{},
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "json null",
			raw:     []byte(`null`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "valid json failing validation zero amount",
			raw:     []byte(`{"tx_id":"tx_1","account_id":"acct_1","amount_cents":0,"fee_bps":100}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "valid json failing validation fee_bps out of range",
			raw:     []byte(`{"tx_id":"tx_1","account_id":"acct_1","amount_cents":5000,"fee_bps":10001}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "valid json failing validation empty tx_id",
			raw:     []byte(`{"tx_id":"","account_id":"acct_1","amount_cents":5000,"fee_bps":100}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement(tc.raw)
			if (err != nil) != tc.wantErr {
				t.Fatalf("DecodeSettlement() error = %v, wantErr = %v", err, tc.wantErr)
			}
			if got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
		})
	}
}
