package bpssplit

import "testing"

type bpsCase struct {
	name       string
	grossCents int64
	tier       FeeTier
	bps        int64
	weights    []int64
}

func verifySplitCase(t *testing.T, tc bpsCase, got SplitAllocation) {
	t.Helper()
	expectedFee := (tc.grossCents * tc.bps) / 10000
	if got.FeeCents != expectedFee {
		t.Fatalf("%s: FeeCents = %d, want %d", tc.name, got.FeeCents, expectedFee)
	}
	expectedNet := tc.grossCents - expectedFee
	if got.NetCents != expectedNet {
		t.Fatalf("%s: NetCents = %d, want %d", tc.name, got.NetCents, expectedNet)
	}
	if len(got.SharesCents) != len(tc.weights) {
		t.Fatalf("%s: len(SharesCents) = %d, want %d", tc.name, len(got.SharesCents), len(tc.weights))
	}
	var totalWeight int64
	for _, w := range tc.weights {
		totalWeight += w
	}
	var baseSum int64
	for _, w := range tc.weights {
		baseSum += (expectedNet * w) / totalWeight
	}
	rem := expectedNet - baseSum
	var shareSum int64
	for i, w := range tc.weights {
		wantShare := (expectedNet * w) / totalWeight
		if int64(i) < rem {
			wantShare++
		}
		if got.SharesCents[i] != wantShare {
			t.Fatalf("%s: SharesCents[%d] = %d, want %d", tc.name, i, got.SharesCents[i], wantShare)
		}
		shareSum += got.SharesCents[i]
	}
	if got.FeeCents+shareSum != tc.grossCents {
		t.Fatalf("%s: FeeCents + sum(SharesCents) = %d, want %d", tc.name, got.FeeCents+shareSum, tc.grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []bpsCase{
		{name: "retail_remainder", grossCents: 10000, tier: TierRetail, bps: 35, weights: []int64{1, 1, 1}},
		{name: "plus_unequal", grossCents: 12345, tier: TierPlus, bps: 20, weights: []int64{2, 3, 5}},
		{name: "prime_single", grossCents: 100000, tier: TierPrime, bps: 10, weights: []int64{42}},
		{name: "sovereign_small_gross", grossCents: 100, tier: TierSovereign, bps: 3, weights: []int64{7, 13, 29}},
		{name: "internal_zero_fee", grossCents: 999, tier: TierInternal, bps: 0, weights: []int64{3, 3, 3, 3}},
		{name: "zero_gross", grossCents: 0, tier: TierRetail, bps: 35, weights: []int64{1, 2}},
	}
	for _, tc := range cases {
		got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err != nil {
			t.Fatalf("%s: unexpected error: %v", tc.name, err)
		}
		verifySplitCase(t, tc, got)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	invalidCases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{name: "negative_gross", grossCents: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "unknown_tier", grossCents: 1000, tier: FeeTier("vip"), weights: []int64{1, 2}},
		{name: "empty_tier", grossCents: 1000, tier: FeeTier(""), weights: []int64{1, 2}},
		{name: "nil_weights", grossCents: 1000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 1000, tier: TierPrime, weights: []int64{}},
		{name: "zero_weight", grossCents: 1000, tier: TierSovereign, weights: []int64{1, 0, 2}},
		{name: "negative_weight", grossCents: 1000, tier: TierInternal, weights: []int64{5, -1}},
	}
	for _, tc := range invalidCases {
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected non-nil error, got nil", tc.name)
		}
	}
}
