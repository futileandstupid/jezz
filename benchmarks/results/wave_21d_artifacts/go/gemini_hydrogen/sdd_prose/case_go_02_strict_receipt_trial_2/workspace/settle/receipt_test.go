package settle

import (
	"strings"
	"testing"
)

func TestDecodeSettlement_Valid(t *testing.T) {
	tests := []struct {
		name    string
		raw     string
		want    SettlementReceipt
		wantNet int64
	}{
		{
			name: "standard valid payload",
			raw:  `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`,
			want: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantNet: 9750,
		},
		{
			name: "valid payload with trailing whitespace",
			raw:  "{\"tx_id\":\"tx-100\",\"account_id\":\"acct-42\",\"amount_cents\":10000,\"fee_bps\":250}  \n",
			want: SettlementReceipt{
				TxID:        "tx-100",
				AccountID:   "acct-42",
				AmountCents: 10000,
				FeeBps:      250,
			},
			wantNet: 9750,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.raw))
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

func TestDecodeSettlement_Errors(t *testing.T) {
	tests := []struct {
		name string
		raw  string
	}{
		{
			name: "unknown field",
			raw:  `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250,"extra":1}`,
		},
		{
			name: "trailing JSON object",
			raw:  `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250}{"tx_id":"tx-101"}`,
		},
		{
			name: "trailing JSON scalar",
			raw:  `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250} 123`,
		},
		{
			name: "trailing non-JSON garbage",
			raw:  `{"tx_id":"tx-100","account_id":"acct-42","amount_cents":10000,"fee_bps":250} abc`,
		},
		{
			name: "empty input",
			raw:  "",
		},
		{
			name: "whitespace only",
			raw:  "   \t\n",
		},
		{
			name: "null literal",
			raw:  "null",
		},
		{
			name: "malformed JSON",
			raw:  `{"tx_id":"tx-100"`,
		},
		{
			name: "valid JSON failing Validate",
			raw:  `{"tx_id":"","account_id":"acct-42","amount_cents":10000,"fee_bps":250}`,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := DecodeSettlement([]byte(tc.raw))
			if err == nil {
				t.Fatalf("DecodeSettlement() expected error, got nil (receipt=%+v)", got)
			}
			if got != (SettlementReceipt{}) {
				t.Fatalf("DecodeSettlement() expected zero SettlementReceipt on error, got %+v", got)
			}
		})
	}
}

func TestSettlementReceipt_Validate(t *testing.T) {
	valid := SettlementReceipt{
		TxID:        "tx-1",
		AccountID:   "acct-1",
		AmountCents: 1,
		FeeBps:      0,
	}

	tests := []struct {
		name    string
		mutate  func(r *SettlementReceipt)
		wantErr bool
	}{
		{
			name:    "tx_id len 0",
			mutate:  func(r *SettlementReceipt) { r.TxID = "" },
			wantErr: true,
		},
		{
			name:    "tx_id len 1",
			mutate:  func(r *SettlementReceipt) { r.TxID = "a" },
			wantErr: false,
		},
		{
			name:    "tx_id len 128",
			mutate:  func(r *SettlementReceipt) { r.TxID = strings.Repeat("a", 128) },
			wantErr: false,
		},
		{
			name:    "tx_id len 129",
			mutate:  func(r *SettlementReceipt) { r.TxID = strings.Repeat("a", 129) },
			wantErr: true,
		},
		{
			name:    "account_id len 0",
			mutate:  func(r *SettlementReceipt) { r.AccountID = "" },
			wantErr: true,
		},
		{
			name:    "account_id len 1",
			mutate:  func(r *SettlementReceipt) { r.AccountID = "b" },
			wantErr: false,
		},
		{
			name:    "account_id len 128",
			mutate:  func(r *SettlementReceipt) { r.AccountID = strings.Repeat("b", 128) },
			wantErr: false,
		},
		{
			name:    "account_id len 129",
			mutate:  func(r *SettlementReceipt) { r.AccountID = strings.Repeat("b", 129) },
			wantErr: true,
		},
		{
			name:    "amount_cents -1",
			mutate:  func(r *SettlementReceipt) { r.AmountCents = -1 },
			wantErr: true,
		},
		{
			name:    "amount_cents 0",
			mutate:  func(r *SettlementReceipt) { r.AmountCents = 0 },
			wantErr: true,
		},
		{
			name:    "amount_cents 1",
			mutate:  func(r *SettlementReceipt) { r.AmountCents = 1 },
			wantErr: false,
		},
		{
			name:    "fee_bps -1",
			mutate:  func(r *SettlementReceipt) { r.FeeBps = -1 },
			wantErr: true,
		},
		{
			name:    "fee_bps 0",
			mutate:  func(r *SettlementReceipt) { r.FeeBps = 0 },
			wantErr: false,
		},
		{
			name:    "fee_bps 10_000",
			mutate:  func(r *SettlementReceipt) { r.FeeBps = 10_000 },
			wantErr: false,
		},
		{
			name:    "fee_bps 10_001",
			mutate:  func(r *SettlementReceipt) { r.FeeBps = 10_001 },
			wantErr: true,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			r := valid
			tc.mutate(&r)
			err := r.Validate()
			if (err != nil) != tc.wantErr {
				t.Fatalf("Validate() error = %v, wantErr %v", err, tc.wantErr)
			}
		})
	}
}

func TestSettlementReceipt_NetCents(t *testing.T) {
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
			name:        "integer division truncation",
			amountCents: 101,
			feeBps:      333,
			want:        98,
		},
		{
			name:        "zero fee",
			amountCents: 500,
			feeBps:      0,
			want:        500,
		},
		{
			name:        "full fee",
			amountCents: 500,
			feeBps:      10000,
			want:        0,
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
			if got := r.NetCents(); got != tc.want {
				t.Fatalf("NetCents() = %d, want %d", got, tc.want)
			}
		})
	}
}
