package bpssplit

import "testing"

type splitTestCase struct {
	name    string
	gross   int64
	tier    FeeTier
	bps     int64
	weights []int64
}

func verifySplitAllocation(t *testing.T, tc splitTestCase) {
	t.Helper()
	alloc, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights)
	if err != nil {
		t.Fatalf("%s: unexpected error: %v", tc.name, err)
	}
	expectedFee := (tc.gross * tc.bps) / 10000
	if alloc.FeeCents != expectedFee {
		t.Fatalf("%s: FeeCents = %d, want %d", tc.name, alloc.FeeCents, expectedFee)
	}
	expectedNet := tc.gross - expectedFee
	if alloc.NetCents != expectedNet {
		t.Fatalf("%s: NetCents = %d, want %d", tc.name, alloc.NetCents, expectedNet)
	}
	if len(alloc.SharesCents) != len(tc.weights) {
		t.Fatalf("%s: len(SharesCents) = %d, want %d", tc.name, len(alloc.SharesCents), len(tc.weights))
	}
	var weightSum int64
	for _, w := range tc.weights {
		weightSum += w
	}
	var baseSum int64
	for _, w := range tc.weights {
		baseSum += (expectedNet * w) / weightSum
	}
	rem := expectedNet - baseSum
	var shareSum int64
	for i, w := range tc.weights {
		expectedShare := (expectedNet * w) / weightSum
		if int64(i) < rem {
			expectedShare++
		}
		if alloc.SharesCents[i] != expectedShare {
			t.Fatalf("%s: SharesCents[%d] = %d, want %d", tc.name, i, alloc.SharesCents[i], expectedShare)
		}
		shareSum += alloc.SharesCents[i]
	}
	if alloc.FeeCents+shareSum != tc.gross {
		t.Fatalf("%s: FeeCents + sum(SharesCents) = %d, want %d", tc.name, alloc.FeeCents+shareSum, tc.gross)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []splitTestCase{
		{name: "retail_with_remainder", gross: 10000, tier: TierRetail, bps: 35, weights: []int64{1, 1, 1}},
		{name: "plus_unequal_weights", gross: 25000, tier: TierPlus, bps: 20, weights: []int64{2, 3, 5, 7}},
		{name: "prime_prefix_rem", gross: 10007, tier: TierPrime, bps: 10, weights: []int64{1, 2, 3}},
		{name: "sovereign_large_gross", gross: 1000000, tier: TierSovereign, bps: 3, weights: []int64{4, 5, 6}},
		{name: "internal_zero_bps", gross: 103, tier: TierInternal, bps: 0, weights: []int64{1, 1, 1, 1}},
		{name: "zero_gross_cents", gross: 0, tier: TierRetail, bps: 35, weights: []int64{1, 2}},
		{name: "single_weight", gross: 9999, tier: TierPlus, bps: 20, weights: []int64{42}},
	}
	for _, tc := range cases {
		verifySplitAllocation(t, tc)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []splitTestCase{
		{name: "negative_gross_one", gross: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "negative_gross_large", gross: -50000, tier: TierInternal, weights: []int64{5}},
		{name: "unknown_tier_string", gross: 1000, tier: FeeTier("vip"), weights: []int64{1, 1}},
		{name: "empty_tier_string", gross: 1000, tier: FeeTier(""), weights: []int64{1, 1}},
		{name: "empty_weights_slice", gross: 1000, tier: TierPrime, weights: []int64{}},
		{name: "nil_weights_slice", gross: 1000, tier: TierSovereign, weights: nil},
		{name: "zero_weight_single", gross: 1000, tier: TierPlus, weights: []int64{0}},
		{name: "zero_weight_mixed", gross: 1000, tier: TierRetail, weights: []int64{3, 0, 2}},
		{name: "negative_weight", gross: 1000, tier: TierPrime, weights: []int64{4, -1}},
	}
	for _, tc := range cases {
		_, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected non-nil error, got nil", tc.name)
		}
	}
}
