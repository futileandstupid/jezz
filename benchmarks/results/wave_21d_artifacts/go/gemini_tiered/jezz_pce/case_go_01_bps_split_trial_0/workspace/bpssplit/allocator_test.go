package bpssplit

import "testing"

type bpsTierCase struct {
	tier FeeTier
	bps  int64
}

func sumInt64(values []int64) int64 {
	var total int64
	for i := range values {
		total += values[i]
	}
	return total
}

func verifySplitCase(t *testing.T, grossCents int64, tier FeeTier, bps int64, weights []int64) {
	t.Helper()
	alloc, err := AllocateBpsSplit(grossCents, tier, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", grossCents, tier, weights, err)
	}
	if err := alloc.Validate(); err != nil {
		t.Fatalf("SplitAllocation.Validate() failed for (%d, %q, %v): %v", grossCents, tier, weights, err)
	}
	expectedFee := (grossCents * bps) / BpsDenominator
	if alloc.FeeCents != expectedFee {
		t.Fatalf("FeeCents = %d, want %d (gross=%d, tier=%q)", alloc.FeeCents, expectedFee, grossCents, tier)
	}
	expectedNet := grossCents - expectedFee
	if alloc.NetCents != expectedNet {
		t.Fatalf("NetCents = %d, want %d", alloc.NetCents, expectedNet)
	}
	if len(alloc.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(alloc.SharesCents), len(weights))
	}
	verifyShares(t, alloc, weights, grossCents)
}

func verifyShares(t *testing.T, alloc SplitAllocation, weights []int64, grossCents int64) {
	t.Helper()
	weightSum := sumInt64(weights)
	baseShares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		baseShares[i] = (alloc.NetCents * weights[i]) / weightSum
		baseSum += baseShares[i]
	}
	rem := alloc.NetCents - baseSum
	for i := range alloc.SharesCents {
		want := baseShares[i]
		if int64(i) < rem {
			want++
		}
		if alloc.SharesCents[i] != want {
			t.Fatalf("SharesCents[%d] = %d, want %d (rem=%d)", i, alloc.SharesCents[i], want, rem)
		}
	}
	if alloc.FeeCents+sumInt64(alloc.SharesCents) != grossCents {
		t.Fatalf("FeeCents (%d) + sum(SharesCents) (%d) != grossCents (%d)", alloc.FeeCents, sumInt64(alloc.SharesCents), grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []bpsTierCase{
		{tier: TierRetail, bps: 35},
		{tier: TierPlus, bps: 20},
		{tier: TierPrime, bps: 10},
		{tier: TierSovereign, bps: 3},
		{tier: TierInternal, bps: 0},
	}
	grossValues := []int64{0, 1, 999, 10000, 123457, 1000003}
	weightSets := [][]int64{
		{1},
		{1, 1, 1},
		{1, 2, 3},
		{5, 3, 2, 1},
	}
	for ti := range tiers {
		for gi := range grossValues {
			for wi := range weightSets {
				verifySplitCase(t, grossValues[gi], tiers[ti].tier, tiers[ti].bps, weightSets[wi])
			}
		}
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{name: "negative_gross_small", grossCents: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "negative_gross_large", grossCents: -10000, tier: TierInternal, weights: []int64{1}},
		{name: "unknown_tier_value", grossCents: 10000, tier: FeeTier("enterprise"), weights: []int64{1, 2}},
		{name: "empty_tier", grossCents: 10000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil_weights", grossCents: 10000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 10000, tier: TierPrime, weights: []int64{}},
		{name: "zero_single_weight", grossCents: 10000, tier: TierSovereign, weights: []int64{0}},
		{name: "zero_in_weights", grossCents: 10000, tier: TierRetail, weights: []int64{2, 0, 1}},
		{name: "negative_weight", grossCents: 10000, tier: TierPlus, weights: []int64{3, -1}},
	}
	for i := range cases {
		tc := cases[i]
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("case %q: expected non-nil error for gross=%d tier=%q weights=%v", tc.name, tc.grossCents, tc.tier, tc.weights)
		}
	}
}
