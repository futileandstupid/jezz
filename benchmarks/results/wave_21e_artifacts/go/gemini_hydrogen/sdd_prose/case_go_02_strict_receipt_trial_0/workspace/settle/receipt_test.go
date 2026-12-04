package settle

import (
	"strings"
	"testing"
)

func TestSettlementReceiptValidate(t *testing.T) {
	valid128 := strings.Repeat("a", 128)
	invalid129 := strings.Repeat("a", 129)

	tests := []struct {
		name    string
		receipt SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid standard receipt",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 10_000,
				FeeBps:      250,
			},
			wantErr: false,
		},
		{
			name: "valid lower boundaries",
			receipt: SettlementReceipt{
				TxID:        "a",
				AccountID:   "b",
				AmountCents: 1,
				FeeBps:      0,
			},
			wantErr: false,
		},
		{
			name: "valid upper boundaries",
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
			name: "tx_id exceeds 128 bytes",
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
			name: "account_id exceeds 128 bytes",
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
				AmountCents: -50,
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
			name: "fee_bps exceeds 10000",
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
			name: "exact division",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 10_000,
				FeeBps:      250,
			},
			want: 9750,
		},
		{
			name: "integer truncation",
			receipt: SettlementReceipt{
				TxID:        "tx-002",
				AccountID:   "acct-42",
				AmountCents: 105,
				FeeBps:      100,
			},
			want: 104,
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
			name: "100 percent fee",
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
			if got := tc.receipt.NetCents(); got != tc.want {
				t.Fatalf("NetCents() = %d, want %d", got, tc.want)
			}
		})
	}
}

func TestDecodeSettlement(t *testing.T) {
	validReceipt := SettlementReceipt{
		TxID:        "tx-1",
		AccountID:   "acct-1",
		AmountCents: 5000,
		FeeBps:      150,
	}

	tests := []struct {
		name    string
		raw     string
		want    SettlementReceipt
		wantErr bool
	}{
		{
			name:    "valid payload",
			raw:     `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150}`,
			want:    validReceipt,
			wantErr: false,
		},
		{
			name:    "valid payload with trailing whitespace",
			raw:     "{\"tx_id\":\"tx-1\",\"account_id\":\"acct-1\",\"amount_cents\":5000,\"fee_bps\":150} \n\t ",
			want:    validReceipt,
			wantErr: false,
		},
		{
			name:    "unknown field rejected",
			raw:     `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150,"extra":true}`,
			wantErr: true,
		},
		{
			name:    "concatenated json objects rejected",
			raw:     `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150}{"tx_id":"tx-2"}`,
			wantErr: true,
		},
		{
			name:    "trailing primitive token rejected",
			raw:     `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150} 123`,
			wantErr: true,
		},
		{
			name:    "trailing non-json bytes rejected",
			raw:     `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150} garbage`,
			wantErr: true,
		},
		{
			name:    "malformed json rejected",
			raw:     `{"tx_id":`,
			wantErr: true,
		},
		{
			name:    "empty payload rejected",
			raw:     ``,
			wantErr: true,
		},
		{
			name:    "post-decode validation failure",
			raw:     `{"tx_id":"tx-1","account_id":"acct-1","amount_cents":0,"fee_bps":150}`,
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.raw))
			if (err != nil) != tc.wantErr {
				t.Fatalf("DecodeSettlement() error = %v, wantErr %v", err, tc.wantErr)
			}
			if !tc.wantErr && got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
		})
	}
}
