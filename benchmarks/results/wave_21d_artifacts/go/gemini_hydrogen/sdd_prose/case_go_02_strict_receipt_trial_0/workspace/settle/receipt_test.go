package settle

import (
	"strings"
	"testing"
)

func TestDecodeSettlement(t *testing.T) {
	tests := []struct {
		name    string
		input   string
		want    SettlementReceipt
		wantErr bool
	}{
		{
			name:  "valid payload",
			input: `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`,
			want: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantErr: false,
		},
		{
			name:  "valid payload with trailing whitespace",
			input: "{\"tx_id\":\"tx-001\",\"account_id\":\"acct-42\",\"amount_cents\":1000,\"fee_bps\":100}  \n",
			want: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 1000,
				FeeBps:      100,
			},
			wantErr: false,
		},
		{
			name:    "empty input",
			input:   "",
			wantErr: true,
		},
		{
			name:    "malformed json",
			input:   `{"tx_id":"tx-001"`,
			wantErr: true,
		},
		{
			name:    "type mismatch",
			input:   `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":"1000","fee_bps":100}`,
			wantErr: true,
		},
		{
			name:    "unknown json field",
			input:   `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100,"extra":true}`,
			wantErr: true,
		},
		{
			name:    "trailing json token",
			input:   `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} {"extra":1}`,
			wantErr: true,
		},
		{
			name:    "trailing non-json garbage",
			input:   `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} garbage`,
			wantErr: true,
		},
		{
			name:    "post-decode validation failure empty tx_id",
			input:   `{"tx_id":"","account_id":"acct-42","amount_cents":1000,"fee_bps":100}`,
			wantErr: true,
		},
		{
			name:    "post-decode validation failure non-positive amount",
			input:   `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":0,"fee_bps":100}`,
			wantErr: true,
		},
		{
			name:    "post-decode validation failure fee_bps out of range",
			input:   `{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":10001}`,
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.input))
			if (err != nil) != tc.wantErr {
				t.Fatalf("DecodeSettlement() error = %v, wantErr %v", err, tc.wantErr)
			}
			if !tc.wantErr && got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
		})
	}
}

func TestSettlementReceiptValidate(t *testing.T) {
	tests := []struct {
		name    string
		receipt SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid min boundaries",
			receipt: SettlementReceipt{
				TxID:        "a",
				AccountID:   "b",
				AmountCents: 1,
				FeeBps:      0,
			},
			wantErr: false,
		},
		{
			name: "valid max boundaries",
			receipt: SettlementReceipt{
				TxID:        strings.Repeat("t", 128),
				AccountID:   strings.Repeat("a", 128),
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
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "tx_id exceeds 128 bytes",
			receipt: SettlementReceipt{
				TxID:        strings.Repeat("t", 129),
				AccountID:   "acct-1",
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "empty account_id",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "",
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "account_id exceeds 128 bytes",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   strings.Repeat("a", 129),
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "zero amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 0,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: -100,
				FeeBps:      0,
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
			name: "fee_bps above 10000",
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

func TestSettlementReceiptNetCents(t *testing.T) {
	tests := []struct {
		name    string
		receipt SettlementReceipt
		want    int64
	}{
		{
			name: "standard 250 bps fee",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			want: 9750,
		},
		{
			name: "exact integer truncation",
			receipt: SettlementReceipt{
				TxID:        "tx-002",
				AccountID:   "acct-42",
				AmountCents: 1001,
				FeeBps:      333,
			},
			want: 968,
		},
		{
			name: "zero fee",
			receipt: SettlementReceipt{
				TxID:        "tx-003",
				AccountID:   "acct-42",
				AmountCents: 5000,
				FeeBps:      0,
			},
			want: 5000,
		},
		{
			name: "full 10000 bps fee",
			receipt: SettlementReceipt{
				TxID:        "tx-004",
				AccountID:   "acct-42",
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
