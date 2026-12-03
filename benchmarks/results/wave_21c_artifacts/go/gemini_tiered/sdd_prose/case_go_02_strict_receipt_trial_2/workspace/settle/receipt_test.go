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
				AccountID:   "acct_42",
				AmountCents: 10_000,
				FeeBps:      250,
			},
		},
		{
			name: "valid minimum boundary values",
			receipt: SettlementReceipt{
				TxID:        "a",
				AccountID:   "b",
				AmountCents: 1,
				FeeBps:      0,
			},
		},
		{
			name: "valid maximum boundary values",
			receipt: SettlementReceipt{
				TxID:        strings.Repeat("x", 128),
				AccountID:   strings.Repeat("y", 128),
				AmountCents: 1,
				FeeBps:      10_000,
			},
		},
		{
			name: "empty tx_id",
			receipt: SettlementReceipt{
				TxID:        "",
				AccountID:   "acct_42",
				AmountCents: 100,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "tx_id exceeds 128 bytes",
			receipt: SettlementReceipt{
				TxID:        strings.Repeat("x", 129),
				AccountID:   "acct_42",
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
			name: "account_id exceeds 128 bytes",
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
				AccountID:   "acct_42",
				AmountCents: 0,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_42",
				AmountCents: -10_000,
				FeeBps:      10,
			},
			wantErr: true,
		},
		{
			name: "negative fee_bps",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_42",
				AmountCents: 100,
				FeeBps:      -1,
			},
			wantErr: true,
		},
		{
			name: "fee_bps above 10000",
			receipt: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_42",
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
			name:    "standard 250 bps fee",
			receipt: SettlementReceipt{AmountCents: 10_000, FeeBps: 250},
			want:    9_750,
		},
		{
			name:    "integer truncation 333 at 100 bps",
			receipt: SettlementReceipt{AmountCents: 333, FeeBps: 100},
			want:    330,
		},
		{
			name:    "integer truncation 1 cent at 9999 bps",
			receipt: SettlementReceipt{AmountCents: 1, FeeBps: 9_999},
			want:    1,
		},
		{
			name:    "zero fee bps",
			receipt: SettlementReceipt{AmountCents: 12_345, FeeBps: 0},
			want:    12_345,
		},
		{
			name:    "full 10000 fee bps",
			receipt: SettlementReceipt{AmountCents: 12_345, FeeBps: 10_000},
			want:    0,
		},
		{
			name:    "large int64 without float precision loss",
			receipt: SettlementReceipt{AmountCents: 9_007_199_254_740_993, FeeBps: 100},
			want:    8_917_127_262_193_584,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := tc.receipt.NetCents()
			if got != tc.want {
				t.Fatalf("NetCents() = %d, want %d", got, tc.want)
			}
			fee := (tc.receipt.AmountCents * tc.receipt.FeeBps) / 10_000
			if got+fee != tc.receipt.AmountCents {
				t.Fatalf("cent conservation violated: net(%d) + fee(%d) != amount(%d)", got, fee, tc.receipt.AmountCents)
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
			name: "valid payload",
			raw:  []byte(`{"tx_id":"tx_001","account_id":"acct_42","amount_cents":10000,"fee_bps":250}`),
			want: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_42",
				AmountCents: 10_000,
				FeeBps:      250,
			},
		},
		{
			name: "valid payload with trailing whitespace",
			raw:  []byte("{\"tx_id\":\"tx_001\",\"account_id\":\"acct_42\",\"amount_cents\":10000,\"fee_bps\":250} \n\t "),
			want: SettlementReceipt{
				TxID:        "tx_001",
				AccountID:   "acct_42",
				AmountCents: 10_000,
				FeeBps:      250,
			},
		},
		{
			name:    "reject unknown field",
			raw:     []byte(`{"tx_id":"tx_001","account_id":"acct_42","amount_cents":5000,"fee_bps":100,"extra":"unexpected"}`),
			wantErr: true,
		},
		{
			name:    "reject trailing second json object",
			raw:     []byte(`{"tx_id":"tx_001","account_id":"acct_42","amount_cents":5000,"fee_bps":100} {"tx_id":"tx_002"}`),
			wantErr: true,
		},
		{
			name:    "reject trailing number",
			raw:     []byte(`{"tx_id":"tx_001","account_id":"acct_42","amount_cents":5000,"fee_bps":100} 123`),
			wantErr: true,
		},
		{
			name:    "reject trailing garbage",
			raw:     []byte(`{"tx_id":"tx_001","account_id":"acct_42","amount_cents":5000,"fee_bps":100} garbage`),
			wantErr: true,
		},
		{
			name:    "reject empty input",
			raw:     []byte(""),
			wantErr: true,
		},
		{
			name:    "reject whitespace-only input",
			raw:     []byte(" \n\t "),
			wantErr: true,
		},
		{
			name:    "reject null payload",
			raw:     []byte("null"),
			wantErr: true,
		},
		{
			name:    "reject malformed json",
			raw:     []byte(`{"tx_id":`),
			wantErr: true,
		},
		{
			name:    "reject string amount_cents",
			raw:     []byte(`{"tx_id":"tx_001","account_id":"acct_42","amount_cents":"5000","fee_bps":100}`),
			wantErr: true,
		},
		{
			name:    "reject float amount_cents",
			raw:     []byte(`{"tx_id":"tx_001","account_id":"acct_42","amount_cents":50.5,"fee_bps":100}`),
			wantErr: true,
		},
		{
			name:    "reject invalid domain values",
			raw:     []byte(`{"tx_id":"","account_id":"acct_42","amount_cents":5000,"fee_bps":100}`),
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement(tc.raw)
			if (err != nil) != tc.wantErr {
				t.Fatalf("DecodeSettlement() error = %v, wantErr = %v", err, tc.wantErr)
			}
			if tc.wantErr && got != (SettlementReceipt{}) {
				t.Fatalf("DecodeSettlement() returned non-zero receipt %+v on error", got)
			}
			if !tc.wantErr && got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
		})
	}
}
