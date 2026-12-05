package settle

import (
	"strings"
	"testing"
)

func TestSettlementReceiptValidate(t *testing.T) {
	maxID := strings.Repeat("a", 128)
	oversizedID := strings.Repeat("a", 129)

	tests := []struct {
		name    string
		receipt SettlementReceipt
		wantErr bool
	}{
		{
			name: "valid nominal receipt",
			receipt: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantErr: false,
		},
		{
			name: "boundary valid max lengths min amount min fee",
			receipt: SettlementReceipt{
				TxID:        maxID,
				AccountID:   maxID,
				AmountCents: 1,
				FeeBps:      0,
			},
			wantErr: false,
		},
		{
			name: "boundary valid max fee",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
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
			name: "oversized tx_id",
			receipt: SettlementReceipt{
				TxID:        oversizedID,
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
			name: "oversized account_id",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   oversizedID,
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
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: -50,
				FeeBps:      100,
			},
			wantErr: true,
		},
		{
			name: "negative fee_bps",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 1000,
				FeeBps:      -1,
			},
			wantErr: true,
		},
		{
			name: "excessive fee_bps",
			receipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 1000,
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
		name        string
		amountCents int64
		feeBps      int64
		want        int64
	}{
		{
			name:        "nominal 2.5 percent fee",
			amountCents: 10000,
			feeBps:      250,
			want:        9750,
		},
		{
			name:        "zero fee",
			amountCents: 12345,
			feeBps:      0,
			want:        12345,
		},
		{
			name:        "full 100 percent fee",
			amountCents: 12345,
			feeBps:      10_000,
			want:        0,
		},
		{
			name:        "non-divisible integer truncation",
			amountCents: 1001,
			feeBps:      333,
			want:        968,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			r := SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: tc.amountCents,
				FeeBps:      tc.feeBps,
			}
			got := r.NetCents()
			if got != tc.want {
				t.Fatalf("NetCents() = %d, want %d", got, tc.want)
			}
		})
	}
}

func TestDecodeSettlement(t *testing.T) {
	tests := []struct {
		name        string
		raw         []byte
		wantReceipt SettlementReceipt
		wantNet     int64
		wantErr     bool
	}{
		{
			name: "valid single JSON object",
			raw:  []byte(`{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`),
			wantReceipt: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantNet: 9750,
			wantErr: false,
		},
		{
			name: "valid JSON with trailing whitespace",
			raw:  []byte("{\"tx_id\":\"tx-1\",\"account_id\":\"acct-1\",\"amount_cents\":500,\"fee_bps\":0}   \n"),
			wantReceipt: SettlementReceipt{
				TxID:        "tx-1",
				AccountID:   "acct-1",
				AmountCents: 500,
				FeeBps:      0,
			},
			wantNet: 500,
			wantErr: false,
		},
		{
			name:    "trailing second JSON object",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":500,"fee_bps":0}{"extra":1}`),
			wantErr: true,
		},
		{
			name:    "trailing non-JSON text",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":500,"fee_bps":0} trailing`),
			wantErr: true,
		},
		{
			name:    "unknown JSON field",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":500,"fee_bps":100,"currency":"USD"}`),
			wantErr: true,
		},
		{
			name:    "empty payload",
			raw:     []byte{},
			wantErr: true,
		},
		{
			name:    "truncated JSON",
			raw:     []byte(`{"tx_id":`),
			wantErr: true,
		},
		{
			name:    "wrong field type",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":"100","fee_bps":0}`),
			wantErr: true,
		},
		{
			name:    "null JSON",
			raw:     []byte(`null`),
			wantErr: true,
		},
		{
			name:    "valid JSON failing Validate zero amount",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":0,"fee_bps":0}`),
			wantErr: true,
		},
		{
			name:    "valid JSON failing Validate excessive fee_bps",
			raw:     []byte(`{"tx_id":"tx-1","account_id":"acct-1","amount_cents":100,"fee_bps":10001}`),
			wantErr: true,
		},
		{
			name:    "valid JSON failing Validate empty tx_id",
			raw:     []byte(`{"tx_id":"","account_id":"acct-1","amount_cents":100,"fee_bps":0}`),
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement(tc.raw)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("DecodeSettlement() expected error, got nil (receipt=%+v)", got)
				}
				if got != (SettlementReceipt{}) {
					t.Fatalf("DecodeSettlement() on error returned non-zero receipt: %+v", got)
				}
				return
			}
			if err != nil {
				t.Fatalf("DecodeSettlement() unexpected error: %v", err)
			}
			if got != tc.wantReceipt {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.wantReceipt)
			}
			if got.NetCents() != tc.wantNet {
				t.Fatalf("NetCents() = %d, want %d", got.NetCents(), tc.wantNet)
			}
		})
	}
}
