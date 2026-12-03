package settle

import (
	"strings"
	"testing"
)

func TestDecodeSettlement(t *testing.T) {
	tests := []struct {
		name    string
		raw     []byte
		want    SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid payload",
			raw:  []byte(`{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250}`),
			want: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-1",
				AmountCents: 10000,
				FeeBps:      250,
			},
		},
		{
			name: "valid payload with surrounding whitespace",
			raw:  []byte(" \n\t {\"tx_id\":\"tx-100\",\"account_id\":\"acct-1\",\"amount_cents\":10000,\"fee_bps\":250} \n "),
			want: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-1",
				AmountCents: 10000,
				FeeBps:      250,
			},
		},
		{
			name:    "reject unknown field",
			raw:     []byte(`{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250,"extra":true}`),
			wantErr: true,
		},
		{
			name:    "reject nil input",
			raw:     nil,
			wantErr: true,
		},
		{
			name:    "reject empty input",
			raw:     []byte{},
			wantErr: true,
		},
		{
			name:    "reject whitespace-only input",
			raw:     []byte("  \t\n "),
			wantErr: true,
		},
		{
			name:    "reject malformed JSON",
			raw:     []byte(`{"tx_id":"tx-100"`),
			wantErr: true,
		},
		{
			name:    "reject field type mismatch",
			raw:     []byte(`{"tx_id":"tx-100","account_id":"acct-1","amount_cents":"10000","fee_bps":250}`),
			wantErr: true,
		},
		{
			name:    "reject trailing JSON object",
			raw:     []byte(`{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250} {}`),
			wantErr: true,
		},
		{
			name:    "reject trailing non-JSON text",
			raw:     []byte(`{"tx_id":"tx-100","account_id":"acct-1","amount_cents":10000,"fee_bps":250} trailing`),
			wantErr: true,
		},
		{
			name:    "reject structurally valid JSON failing validation",
			raw:     []byte(`{"tx_id":"tx-100","account_id":"acct-1","amount_cents":0,"fee_bps":250}`),
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement(tc.raw)
			if (err != nil) != tc.wantErr {
				t.Fatalf("DecodeSettlement() error = %v, wantErr %v", err, tc.wantErr)
			}
			if tc.wantErr {
				if got != (SettlementReceipt{}) {
					t.Fatalf("DecodeSettlement() on error = %+v, want zero value", got)
				}
				return
			}
			if got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
		})
	}
}

func TestSettlementReceiptValidate(t *testing.T) {
	valid := SettlementReceipt{
		TxID:        "tx-100",
		AccountID:   "acct-1",
		AmountCents: 10000,
		FeeBps:      250,
	}

	tests := []struct {
		name    string
		receipt SettlementReceipt
		wantErr bool
	}{
		{
			name:    "valid receipt",
			receipt: valid,
			wantErr: false,
		},
		{
			name: "empty tx_id",
			receipt: func() SettlementReceipt {
				r := valid
				r.TxID = ""
				return r
			}(),
			wantErr: true,
		},
		{
			name: "tx_id length 1",
			receipt: func() SettlementReceipt {
				r := valid
				r.TxID = "a"
				return r
			}(),
			wantErr: false,
		},
		{
			name: "tx_id length 128",
			receipt: func() SettlementReceipt {
				r := valid
				r.TxID = strings.Repeat("a", 128)
				return r
			}(),
			wantErr: false,
		},
		{
			name: "tx_id length 129",
			receipt: func() SettlementReceipt {
				r := valid
				r.TxID = strings.Repeat("a", 129)
				return r
			}(),
			wantErr: true,
		},
		{
			name: "empty account_id",
			receipt: func() SettlementReceipt {
				r := valid
				r.AccountID = ""
				return r
			}(),
			wantErr: true,
		},
		{
			name: "account_id length 1",
			receipt: func() SettlementReceipt {
				r := valid
				r.AccountID = "b"
				return r
			}(),
			wantErr: false,
		},
		{
			name: "account_id length 128",
			receipt: func() SettlementReceipt {
				r := valid
				r.AccountID = strings.Repeat("b", 128)
				return r
			}(),
			wantErr: false,
		},
		{
			name: "account_id length 129",
			receipt: func() SettlementReceipt {
				r := valid
				r.AccountID = strings.Repeat("b", 129)
				return r
			}(),
			wantErr: true,
		},
		{
			name: "amount_cents -1",
			receipt: func() SettlementReceipt {
				r := valid
				r.AmountCents = -1
				return r
			}(),
			wantErr: true,
		},
		{
			name: "amount_cents 0",
			receipt: func() SettlementReceipt {
				r := valid
				r.AmountCents = 0
				return r
			}(),
			wantErr: true,
		},
		{
			name: "amount_cents 1",
			receipt: func() SettlementReceipt {
				r := valid
				r.AmountCents = 1
				return r
			}(),
			wantErr: false,
		},
		{
			name: "fee_bps -1",
			receipt: func() SettlementReceipt {
				r := valid
				r.FeeBps = -1
				return r
			}(),
			wantErr: true,
		},
		{
			name: "fee_bps 0",
			receipt: func() SettlementReceipt {
				r := valid
				r.FeeBps = 0
				return r
			}(),
			wantErr: false,
		},
		{
			name: "fee_bps 10000",
			receipt: func() SettlementReceipt {
				r := valid
				r.FeeBps = 10_000
				return r
			}(),
			wantErr: false,
		},
		{
			name: "fee_bps 10001",
			receipt: func() SettlementReceipt {
				r := valid
				r.FeeBps = 10_001
				return r
			}(),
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
			name: "exact integer truncation",
			receipt: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-1",
				AmountCents: 10005,
				FeeBps:      250,
			},
			want: 9755,
		},
		{
			name: "zero fee",
			receipt: SettlementReceipt{
				TxID:        "tx-101",
				AccountID:   "acct-1",
				AmountCents: 10005,
				FeeBps:      0,
			},
			want: 10005,
		},
		{
			name: "full fee",
			receipt: SettlementReceipt{
				TxID:        "tx-102",
				AccountID:   "acct-1",
				AmountCents: 10005,
				FeeBps:      10_000,
			},
			want: 0,
		},
		{
			name: "small amount where fee truncates to zero",
			receipt: SettlementReceipt{
				TxID:        "tx-103",
				AccountID:   "acct-1",
				AmountCents: 1,
				FeeBps:      250,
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
