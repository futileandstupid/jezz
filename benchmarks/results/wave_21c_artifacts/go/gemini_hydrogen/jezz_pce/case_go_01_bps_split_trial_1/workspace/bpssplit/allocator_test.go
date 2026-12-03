package bpssplit

import "testing"

func verifySplitCase(t *testing.T, gross int64, tier FeeTier, bps int64, weights []int64) {
	t.Helper()
	got, err := AllocateBpsSplit(gross, tier, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", gross, tier, weights, err)
	}
	expectedFee := (gross * bps) / 10000
	if got.FeeCents != expectedFee {
		t.Fatalf("FeeCents = %d, want %d", got.FeeCents, expectedFee)
	}
	expectedNet := gross - expectedFee
	if got.NetCents != expectedNet {
		t.Fatalf("NetCents = %d, want %d", got.NetCents, expectedNet)
	}
	if len(got.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
	}
	var totalWeight int64
	for _, w := range weights {
		totalWeight += w
	}
	var sumBase int64
	bases := make([]int64, len(weights))
	for i, w := range weights {
		bases[i] = (expectedNet * w) / totalWeight
		sumBase += bases[i]
	}
	rem := expectedNet - sumBase
	var sumShares int64
	for i, share := range got.SharesCents {
		expectedShare := bases[i]
		if int64(i) < rem {
			expectedShare++
		}
		if share != expectedShare {
			t.Fatalf("SharesCents[%d] = %d, want %d", i, share, expectedShare)
		}
		sumShares += share
	}
	if got.FeeCents+sumShares != gross {
		t.Fatalf("FeeCents (%d) + sum(SharesCents) (%d) != gross (%d)", got.FeeCents, sumShares, gross)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []struct {
		tier FeeTier
		bps  int64
	}{
		{TierRetail, 35},
		{TierPlus, 20},
		{TierPrime, 10},
		{TierSovereign, 3},
		{TierInternal, 0},
	}
	grossValues := []int64{0, 1, 9999, 10000, 10001, 123456, 1000000}
	weightSets := [][]int64{
		{1},
		{1, 1, 1},
		{1, 2, 3},
		{7, 11, 13, 17},
	}
	for _, tc := range tiers {
		for _, gross := range grossValues {
			for _, weights := range weightSets {
				verifySplitCase(t, gross, tc.tier, tc.bps, weights)
			}
		}
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []struct {
		name    string
		gross   int64
		tier    FeeTier
		weights []int64
	}{
		{"negative_gross_minus_one", -1, TierRetail, []int64{1, 2}},
		{"negative_gross_large", -10000, TierInternal, []int64{1}},
		{"unknown_tier_empty", 10000, FeeTier(""), []int64{1, 2}},
		{"unknown_tier_vip", 10000, FeeTier("vip"), []int64{1, 2}},
		{"unknown_tier_case", 10000, FeeTier("RETAIL"), []int64{1}},
		{"empty_weights_nil", 10000, TierPlus, nil},
		{"empty_weights_slice", 10000, TierPrime, []int64{}},
		{"zero_weight_single", 10000, TierSovereign, []int64{0}},
		{"zero_weight_middle", 10000, TierRetail, []int64{10, 0, 5}},
		{"negative_weight_single", 10000, TierPlus, []int64{-5}},
		{"negative_weight_tail", 10000, TierInternal, []int64{3, 4, -1}},
	}
	for _, tc := range cases {
		_, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected non-nil error, got nil", tc.name)
		}
	}
}
