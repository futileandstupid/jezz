package settle

import (
	"strings"
	"testing"
)

func TestSettlementReceiptValidate(t *testing.T) {
	maxID := strings.Repeat("a", 128)
	tooLongID := strings.Repeat("a", 129)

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
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantErr: false,
		},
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
				TxID:        maxID,
				AccountID:   maxID,
				AmountCents: 1,
				FeeBps:      10_000,
			},
			wantErr: false,
		},
		{
			name: "empty tx_id",
			receipt: SettlementReceipt{
				TxID:        "",
				AccountID:   "acct-42",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "tx_id too long",
			receipt: SettlementReceipt{
				TxID:        tooLongID,
				AccountID:   "acct-42",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "empty account_id",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "account_id too long",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   tooLongID,
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "zero amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 0,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: -1,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative fee_bps",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 100,
				FeeBps:      -1,
			},
			wantErr: true,
		},
		{
			name: "fee_bps above max",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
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
			name: "standard fee",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			want: 9750,
		},
		{
			name: "deterministic integer truncation",
			receipt: SettlementReceipt{
				TxID:        "tx-002",
				AccountID:   "acct-42",
				AmountCents: 105,
				FeeBps:      150,
			},
			want: 104,
		},
		{
			name: "zero fee boundary",
			receipt: SettlementReceipt{
				TxID:        "tx-003",
				AccountID:   "acct-42",
				AmountCents: 1,
				FeeBps:      0,
			},
			want: 1,
		},
		{
			name: "full fee boundary",
			receipt: SettlementReceipt{
				TxID:        "tx-004",
				AccountID:   "acct-42",
				AmountCents: 1,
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
	tests := []struct {
		name    string
		raw     string
		want    SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid json with surrounding whitespace",
			raw:  "  {\"tx_id\":\"tx-100\",\"account_id\":\"acct-1\",\"amount_cents\":5000,\"fee_bps\":100} \n\t ",
			want: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-1",
				AmountCents: 5000,
				FeeBps:      100,
			},
			wantErr: false,
		},
		{
			name:    "unknown field rejected",
			raw:     `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":5000,"fee_bps":100,"extra":true}`,
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "empty input rejected",
			raw:     "",
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "whitespace only rejected",
			raw:     "   \n\t ",
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "malformed json rejected",
			raw:     `{"tx_id":"tx-100",`,
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing object rejected",
			raw:     `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":5000,"fee_bps":100}{}`,
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing scalar token rejected",
			raw:     `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":5000,"fee_bps":100} 123`,
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing invalid syntax rejected",
			raw:     `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":5000,"fee_bps":100} ???`,
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "validation failure returns zero struct",
			raw:     `{"tx_id":"tx-100","account_id":"acct-1","amount_cents":0,"fee_bps":100}`,
			want:    SettlementReceipt{},
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.raw))
			if (err != nil) != tc.wantErr {
				t.Fatalf("DecodeSettlement() error = %v, wantErr %v", err, tc.wantErr)
			}
			if got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
		})
	}
}
