package bpssplit

import "testing"

type bpsCase struct {
	name       string
	grossCents int64
	tier       FeeTier
	bps        int64
	weights    []int64
	wantShares []int64
}

func sumInt64(vals []int64) int64 {
	var total int64
	for _, v := range vals {
		total += v
	}
	return total
}

func assertSharesEqual(t *testing.T, name string, got []int64, want []int64) {
	t.Helper()
	if len(got) != len(want) {
		t.Fatalf("%s: got %d shares, want %d", name, len(got), len(want))
	}
	for idx := range want {
		if got[idx] != want[idx] {
			t.Fatalf("%s: share[%d] = %d, want %d", name, idx, got[idx], want[idx])
		}
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []bpsCase{
		{
			name:       "retail_with_remainder",
			grossCents: 10000,
			tier:       TierRetail,
			bps:        35,
			weights:    []int64{1, 1, 1},
			wantShares: []int64{3322, 3322, 3321},
		},
		{
			name:       "plus_even_split",
			grossCents: 10000,
			tier:       TierPlus,
			bps:        20,
			weights:    []int64{3, 1},
			wantShares: []int64{7485, 2495},
		},
		{
			name:       "prime_remainder_prefix",
			grossCents: 10000,
			tier:       TierPrime,
			bps:        10,
			weights:    []int64{1, 2, 3},
			wantShares: []int64{1665, 3330, 4995},
		},
		{
			name:       "sovereign_small_gross",
			grossCents: 100,
			tier:       TierSovereign,
			bps:        3,
			weights:    []int64{1, 1, 1},
			wantShares: []int64{34, 33, 33},
		},
		{
			name:       "internal_zero_fee",
			grossCents: 101,
			tier:       TierInternal,
			bps:        0,
			weights:    []int64{1, 1, 1, 1},
			wantShares: []int64{26, 25, 25, 25},
		},
		{
			name:       "zero_gross_cents",
			grossCents: 0,
			tier:       TierRetail,
			bps:        35,
			weights:    []int64{2, 5},
			wantShares: []int64{0, 0},
		},
	}

	for _, tc := range cases {
		got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		wantFee := (tc.grossCents * tc.bps) / 10000
		if got.FeeCents != wantFee {
			t.Fatalf("%s: FeeCents = %d, want %d", tc.name, got.FeeCents, wantFee)
		}
		if got.NetCents != tc.grossCents-wantFee {
			t.Fatalf("%s: NetCents = %d, want %d", tc.name, got.NetCents, tc.grossCents-wantFee)
		}
		if got.FeeCents+sumInt64(got.SharesCents) != tc.grossCents {
			t.Fatalf("%s: FeeCents + sum(SharesCents) = %d, want %d", tc.name, got.FeeCents+sumInt64(got.SharesCents), tc.grossCents)
		}
		assertSharesEqual(t, tc.name, got.SharesCents, tc.wantShares)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	type invalidCase struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}
	cases := []invalidCase{
		{name: "negative_gross", grossCents: -1, tier: TierRetail, weights: []int64{1}},
		{name: "unknown_tier", grossCents: 1000, tier: FeeTier("gold"), weights: []int64{1}},
		{name: "empty_tier", grossCents: 1000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil_weights", grossCents: 1000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 1000, tier: TierPlus, weights: []int64{}},
		{name: "zero_weight", grossCents: 1000, tier: TierPrime, weights: []int64{1, 0}},
		{name: "negative_weight", grossCents: 1000, tier: TierSovereign, weights: []int64{2, -3}},
	}

	for _, tc := range cases {
		if _, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights); err == nil {
			t.Fatalf("%s: expected non-nil error", tc.name)
		}
	}
}
