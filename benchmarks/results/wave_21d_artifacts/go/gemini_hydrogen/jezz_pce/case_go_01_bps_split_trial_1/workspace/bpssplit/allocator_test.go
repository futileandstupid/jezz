package bpssplit

import "testing"

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		bps        int64
		weights    []int64
		wantShares []int64
	}{
		{
			name:       "retail_remainder_prefix",
			grossCents: 10000,
			tier:       TierRetail,
			bps:        35,
			weights:    []int64{1, 1, 1},
			wantShares: []int64{3322, 3322, 3321},
		},
		{
			name:       "plus_weighted_split",
			grossCents: 10003,
			tier:       TierPlus,
			bps:        20,
			weights:    []int64{2, 3, 5},
			wantShares: []int64{1997, 2995, 4991},
		},
		{
			name:       "prime_exact_split",
			grossCents: 20000,
			tier:       TierPrime,
			bps:        10,
			weights:    []int64{1, 3},
			wantShares: []int64{4995, 14985},
		},
		{
			name:       "sovereign_small_gross",
			grossCents: 1000,
			tier:       TierSovereign,
			bps:        3,
			weights:    []int64{1, 1, 1, 1},
			wantShares: []int64{250, 250, 250, 250},
		},
		{
			name:       "internal_zero_fee",
			grossCents: 7,
			tier:       TierInternal,
			bps:        0,
			weights:    []int64{1, 1, 1},
			wantShares: []int64{3, 2, 2},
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
		alloc, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		wantFee := (tc.grossCents * tc.bps) / 10000
		if alloc.FeeCents != wantFee {
			t.Fatalf("%s: FeeCents = %d, want %d", tc.name, alloc.FeeCents, wantFee)
		}
		wantNet := tc.grossCents - wantFee
		if alloc.NetCents != wantNet {
			t.Fatalf("%s: NetCents = %d, want %d", tc.name, alloc.NetCents, wantNet)
		}
		assertSharesEqual(t, tc.name, alloc.SharesCents, tc.wantShares, alloc.FeeCents, tc.grossCents)
	}
}

func assertSharesEqual(t *testing.T, name string, got []int64, want []int64, fee int64, gross int64) {
	t.Helper()
	if len(got) != len(want) {
		t.Fatalf("%s: len(SharesCents) = %d, want %d", name, len(got), len(want))
	}
	var sum int64
	for i, share := range got {
		if share != want[i] {
			t.Fatalf("%s: SharesCents[%d] = %d, want %d", name, i, share, want[i])
		}
		sum += share
	}
	if fee+sum != gross {
		t.Fatalf("%s: FeeCents(%d) + sum(SharesCents)(%d) = %d, want %d", name, fee, sum, fee+sum, gross)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{name: "negative_gross", grossCents: -1, tier: TierRetail, weights: []int64{1}},
		{name: "unknown_tier", grossCents: 1000, tier: FeeTier("enterprise"), weights: []int64{1}},
		{name: "empty_tier", grossCents: 1000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil_weights", grossCents: 1000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 1000, tier: TierPlus, weights: []int64{}},
		{name: "zero_weight", grossCents: 1000, tier: TierPrime, weights: []int64{1, 0}},
		{name: "negative_weight", grossCents: 1000, tier: TierSovereign, weights: []int64{2, -3}},
	}

	for _, tc := range cases {
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected error for invalid input, got nil", tc.name)
		}
	}
}
