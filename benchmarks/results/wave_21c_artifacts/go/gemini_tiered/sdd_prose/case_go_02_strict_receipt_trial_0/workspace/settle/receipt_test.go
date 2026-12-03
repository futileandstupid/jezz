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
				AmountCents: 10000,
				FeeBps:      250,
			},
		},
		{
			name: "valid 1-byte IDs and minimum amount and zero fee",
			receipt: SettlementReceipt{
				TxID:        "x",
				AccountID:   "y",
				AmountCents: 1,
				FeeBps:      0,
			},
		},
		{
			name: "valid 128-byte IDs and max fee",
			receipt: SettlementReceipt{
				TxID:        valid128,
				AccountID:   valid128,
				AmountCents: 5000,
				FeeBps:      10_000,
			},
		},
		{
			name: "empty tx_id",
			receipt: SettlementReceipt{
				TxID:        "",
				AccountID:   "acct-42",
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "oversized tx_id 129 bytes",
			receipt: SettlementReceipt{
				TxID:        invalid129,
				AccountID:   "acct-42",
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "empty account_id",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "",
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "oversized account_id 129 bytes",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   invalid129,
				AmountCents: 100,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "zero amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 0,
				FeeBps:      0,
			},
			wantErr: true,
		},
		{
			name: "negative amount_cents",
			receipt: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: -100,
				FeeBps:      0,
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
			name: "fee_bps above 10000",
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
			name:        "standard 250 bps",
			amountCents: 10000,
			feeBps:      250,
			want:        9750,
		},
		{
			name:        "non-divisible integer truncation",
			amountCents: 1001,
			feeBps:      333,
			want:        968,
		},
		{
			name:        "zero fee",
			amountCents: 5000,
			feeBps:      0,
			want:        5000,
		},
		{
			name:        "full 10000 bps fee",
			amountCents: 5000,
			feeBps:      10_000,
			want:        0,
		},
		{
			name:        "small amount sub-cent fee",
			amountCents: 1,
			feeBps:      50,
			want:        1,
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

func TestDecodeSettlement(t *testing.T) {
	tests := []struct {
		name        string
		raw         []byte
		want        SettlementReceipt
		wantNet     int64
		wantErr     bool
	}{
		{
			name: "valid payload",
			raw:  []byte(`{"tx_id":"tx-001","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`),
			want: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantNet: 9750,
		},
		{
			name: "valid payload with leading and trailing whitespace",
			raw:  []byte("  \n\t {\"tx_id\":\"tx-001\",\"account_id\":\"acct-42\",\"amount_cents\":1000,\"fee_bps\":100}  \n\t "),
			want: SettlementReceipt{
				TxID:        "tx-001",
				AccountID:   "acct-42",
				AmountCents: 1000,
				FeeBps:      100,
			},
			wantNet: 990,
		},
		{
			name:    "unknown JSON field",
			raw:     []byte(`{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100,"extra":true}`),
			wantErr: true,
		},
		{
			name:    "trailing second JSON object",
			raw:     []byte(`{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100}{"tx_id":"tx-002"}`),
			wantErr: true,
		},
		{
			name:    "trailing non-JSON garbage",
			raw:     []byte(`{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":100} trailing`),
			wantErr: true,
		},
		{
			name:    "empty input",
			raw:     []byte(""),
			wantErr: true,
		},
		{
			name:    "whitespace only input",
			raw:     []byte("   \n\t "),
			wantErr: true,
		},
		{
			name:    "malformed JSON",
			raw:     []byte(`{"tx_id":`),
			wantErr: true,
		},
		{
			name:    "null JSON",
			raw:     []byte("null"),
			wantErr: true,
		},
		{
			name:    "domain validation failure zero amount",
			raw:     []byte(`{"tx_id":"tx-001","account_id":"acct-42","amount_cents":0,"fee_bps":100}`),
			wantErr: true,
		},
		{
			name:    "domain validation failure out of range fee_bps",
			raw:     []byte(`{"tx_id":"tx-001","account_id":"acct-42","amount_cents":1000,"fee_bps":10001}`),
			wantErr: true,
		},
		{
			name:    "domain validation failure missing required fields",
			raw:     []byte(`{"tx_id":"tx-001"}`),
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement(tc.raw)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("DecodeSettlement() error = nil, want non-nil")
				}
				if got != (SettlementReceipt{}) {
					t.Fatalf("DecodeSettlement() returned non-zero receipt %+v on error", got)
				}
				return
			}
			if err != nil {
				t.Fatalf("DecodeSettlement() unexpected error: %v", err)
			}
			if got != tc.want {
				t.Fatalf("DecodeSettlement() = %+v, want %+v", got, tc.want)
			}
			if net := got.NetCents(); net != tc.wantNet {
				t.Fatalf("NetCents() = %d, want %d", net, tc.wantNet)
			}
		})
	}
}
