package bpssplit

import "testing"

type splitCase struct {
	name       string
	grossCents int64
	tier       FeeTier
	bps        int64
	weights    []int64
	wantShares []int64
}

func verifySplitCase(t *testing.T, tc splitCase) {
	t.Helper()
	got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
	if err != nil {
		t.Fatalf("%s: unexpected error: %v", tc.name, err)
	}
	wantFee := (tc.grossCents * tc.bps) / 10_000
	wantNet := tc.grossCents - wantFee
	if got.FeeCents != wantFee {
		t.Fatalf("%s: FeeCents = %d, want %d", tc.name, got.FeeCents, wantFee)
	}
	if got.NetCents != wantNet {
		t.Fatalf("%s: NetCents = %d, want %d", tc.name, got.NetCents, wantNet)
	}
	if len(got.SharesCents) != len(tc.wantShares) {
		t.Fatalf("%s: len(SharesCents) = %d, want %d", tc.name, len(got.SharesCents), len(tc.wantShares))
	}
	var sumShares int64
	for i := range got.SharesCents {
		if got.SharesCents[i] != tc.wantShares[i] {
			t.Fatalf("%s: SharesCents[%d] = %d, want %d", tc.name, i, got.SharesCents[i], tc.wantShares[i])
		}
		sumShares += got.SharesCents[i]
	}
	if got.FeeCents+sumShares != tc.grossCents {
		t.Fatalf("%s: FeeCents + sum(SharesCents) = %d, want %d", tc.name, got.FeeCents+sumShares, tc.grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []splitCase{
		{
			name:       "retail_prefix_rem2",
			grossCents: 10_000,
			tier:       TierRetail,
			bps:        35,
			weights:    []int64{1, 1, 1},
			wantShares: []int64{3322, 3322, 3321},
		},
		{
			name:       "plus_unequal_weights",
			grossCents: 10_003,
			tier:       TierPlus,
			bps:        20,
			weights:    []int64{2, 3, 5},
			wantShares: []int64{1997, 2995, 4991},
		},
		{
			name:       "prime_single_weight",
			grossCents: 50_000,
			tier:       TierPrime,
			bps:        10,
			weights:    []int64{7},
			wantShares: []int64{49_950},
		},
		{
			name:       "sovereign_small_gross",
			grossCents: 1_000,
			tier:       TierSovereign,
			bps:        3,
			weights:    []int64{1, 2, 1},
			wantShares: []int64{250, 500, 250},
		},
		{
			name:       "sovereign_large_gross",
			grossCents: 100_000,
			tier:       TierSovereign,
			bps:        3,
			weights:    []int64{1, 1, 1, 1},
			wantShares: []int64{24_993, 24_993, 24_992, 24_992},
		},
		{
			name:       "internal_zero_fee",
			grossCents: 7,
			tier:       TierInternal,
			bps:        0,
			weights:    []int64{1, 1, 1, 1, 1},
			wantShares: []int64{2, 2, 1, 1, 1},
		},
		{
			name:       "zero_gross_cents",
			grossCents: 0,
			tier:       TierRetail,
			bps:        35,
			weights:    []int64{3, 5},
			wantShares: []int64{0, 0},
		},
	}
	for i := range cases {
		verifySplitCase(t, cases[i])
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{name: "negative_gross", grossCents: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "unknown_tier_empty", grossCents: 1_000, tier: FeeTier(""), weights: []int64{1}},
		{name: "unknown_tier_vip", grossCents: 1_000, tier: FeeTier("vip"), weights: []int64{1, 1}},
		{name: "nil_weights", grossCents: 1_000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 1_000, tier: TierPrime, weights: []int64{}},
		{name: "zero_weight", grossCents: 1_000, tier: TierSovereign, weights: []int64{1, 0, 2}},
		{name: "negative_weight", grossCents: 1_000, tier: TierInternal, weights: []int64{-3, 5}},
	}
	for i := range cases {
		_, err := AllocateBpsSplit(cases[i].grossCents, cases[i].tier, cases[i].weights)
		if err == nil {
			t.Fatalf("%s: expected non-nil error, got nil", cases[i].name)
		}
	}
}
