package bpssplit

import "testing"

type splitTestCase struct {
	name       string
	grossCents int64
	tier       FeeTier
	bps        int64
	weights    []int64
}

func sumInt64(vals []int64) int64 {
	var total int64
	for i := range vals {
		total += vals[i]
	}
	return total
}

func assertSplitCase(t *testing.T, tc splitTestCase) {
	t.Helper()
	alloc, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
	if err != nil {
		t.Fatalf("%s: unexpected error: %v", tc.name, err)
	}
	expectedFee := (tc.grossCents * tc.bps) / 10_000
	if alloc.FeeCents != expectedFee {
		t.Fatalf("%s: fee=%d want=%d", tc.name, alloc.FeeCents, expectedFee)
	}
	expectedNet := tc.grossCents - expectedFee
	if alloc.NetCents != expectedNet {
		t.Fatalf("%s: net=%d want=%d", tc.name, alloc.NetCents, expectedNet)
	}
	if len(alloc.SharesCents) != len(tc.weights) {
		t.Fatalf("%s: shares len=%d want=%d", tc.name, len(alloc.SharesCents), len(tc.weights))
	}
	totalWeight := sumInt64(tc.weights)
	var baseSum int64
	for i := range tc.weights {
		baseSum += (expectedNet * tc.weights[i]) / totalWeight
	}
	rem := expectedNet - baseSum
	for i := range tc.weights {
		expectedShare := (expectedNet * tc.weights[i]) / totalWeight
		if int64(i) < rem {
			expectedShare++
		}
		if alloc.SharesCents[i] != expectedShare {
			t.Fatalf("%s: share[%d]=%d want=%d", tc.name, i, alloc.SharesCents[i], expectedShare)
		}
	}
	if alloc.FeeCents+sumInt64(alloc.SharesCents) != tc.grossCents {
		t.Fatalf("%s: conservation failed", tc.name)
	}
	if err := alloc.Validate(); err != nil {
		t.Fatalf("%s: validate failed: %v", tc.name, err)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []splitTestCase{
		{name: "zero_gross", grossCents: 0, tier: TierRetail, bps: 35, weights: []int64{1, 2}},
		{name: "retail_remainder", grossCents: 10_000, tier: TierRetail, bps: 35, weights: []int64{1, 1, 1}},
		{name: "plus_remainder_prefix", grossCents: 10_001, tier: TierPlus, bps: 20, weights: []int64{1, 2, 3}},
		{name: "prime_exact", grossCents: 20_000, tier: TierPrime, bps: 10, weights: []int64{50, 30, 20}},
		{name: "sovereign_single", grossCents: 100_000, tier: TierSovereign, bps: 3, weights: []int64{7}},
		{name: "internal_zero_fee", grossCents: 1_003, tier: TierInternal, bps: 0, weights: []int64{2, 2, 2, 2}},
	}
	for i := range cases {
		assertSplitCase(t, cases[i])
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
		{name: "large_negative_gross", grossCents: -50_000, tier: TierInternal, weights: []int64{1, 2}},
		{name: "empty_tier", grossCents: 10_000, tier: FeeTier(""), weights: []int64{1}},
		{name: "unknown_tier", grossCents: 10_000, tier: FeeTier("vip"), weights: []int64{1, 2}},
		{name: "nil_weights", grossCents: 10_000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 10_000, tier: TierPrime, weights: []int64{}},
		{name: "zero_weight", grossCents: 10_000, tier: TierSovereign, weights: []int64{0}},
		{name: "negative_weight", grossCents: 10_000, tier: TierRetail, weights: []int64{5, -1, 3}},
		{name: "mixed_zero_weight", grossCents: 10_000, tier: TierPlus, weights: []int64{5, 0}},
	}
	for i := range cases {
		tc := cases[i]
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected error for invalid input, got nil", tc.name)
		}
	}
}
