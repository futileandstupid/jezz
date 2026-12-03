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
			name: "valid nominal receipt",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 100_000,
				FeeBps:      250,
			},
			wantErr: false,
		},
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
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "tx_id exceeds 128 bytes",
			receipt: SettlementReceipt{
				TxID:        invalid129,
				AccountID:   "acct-1",
				AmountCents: 100,
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "empty account_id",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "",
				AmountCents: 100,
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "account_id exceeds 128 bytes",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   invalid129,
				AmountCents: 100,
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "zero amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 0,
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "negative one amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: -1,
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents -500",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: -500,
				FeeBps:      100,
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
			name: "nominal exact fee",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 100_000,
				FeeBps:      250,
			},
			want: 97_500,
		},
		{
			name: "zero fee",
			receipt: SettlementReceipt{
				TxID:        "tx-002",
				AccountID:   "acct-42",
				AmountCents: 1,
				FeeBps:      0,
			},
			want: 1,
		},
		{
			name: "full fee 10000 bps",
			receipt: SettlementReceipt{
				TxID:        "tx-003",
				AccountID:   "acct-42",
				AmountCents: 1,
				FeeBps:      10_000,
			},
			want: 0,
		},
		{
			name: "integer fee truncation",
			receipt: SettlementReceipt{
				TxID:        "tx-004",
				AccountID:   "acct-42",
				AmountCents: 101,
				FeeBps:      333,
			},
			want: 98,
		},
		{
			name: "sub-cent fee truncates to zero",
			receipt: SettlementReceipt{
				TxID:        "tx-005",
				AccountID:   "acct-42",
				AmountCents: 1,
				FeeBps:      9_999,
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
			name: "valid compact JSON",
			raw:  []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150}`),
			want: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 5000,
				FeeBps:      150,
			},
			wantErr: false,
		},
		{
			name: "valid JSON with trailing whitespace",
			raw:  []byte("{\"tx_id\":\"tx-1\",\"account_id\":\"acct-1\",\"amount_cents\":5000,\"fee_bps\":150} \n"),
			want: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 5000,
				FeeBps:      150,
			},
			wantErr: false,
		},
		{
			name:    "unknown JSON field rejected",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150,"extra":true}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "concatenated JSON objects rejected",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150}{"tx_id":"tx-2"}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing non-JSON garbage rejected",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150} trailing`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "trailing JSON primitive rejected",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":5000,"fee_bps":150} null`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "empty input rejected",
			raw:     []byte(""),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "whitespace-only input rejected",
			raw:     []byte("   \n\t  "),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "malformed JSON rejected",
			raw:     []byte("{invalid"),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "wrong field type rejected",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":"5000","fee_bps":150}`),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "JSON null rejected",
			raw:     []byte("null"),
			want:    SettlementReceipt{},
			wantErr: true,
		},
		{
			name:    "syntactically valid JSON failing Validate rejected",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":0,"fee_bps":100}`),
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
