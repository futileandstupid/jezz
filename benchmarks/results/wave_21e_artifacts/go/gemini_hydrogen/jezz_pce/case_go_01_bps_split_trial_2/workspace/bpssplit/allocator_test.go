package bpssplit

import "testing"

type tierBpsCase struct {
	tier FeeTier
	bps  int64
}

type invalidSplitCase struct {
	name       string
	grossCents int64
	tier       FeeTier
	weights    []int64
}

func assertValidSplit(t *testing.T, grossCents int64, tier FeeTier, bps int64, weights []int64) {
	t.Helper()
	got, err := AllocateBpsSplit(grossCents, tier, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", grossCents, tier, weights, err)
	}
	expectedFee := (grossCents * bps) / 10_000
	expectedNet := grossCents - expectedFee
	if got.FeeCents != expectedFee || got.NetCents != expectedNet {
		t.Fatalf("tier %q gross %d: got fee=%d net=%d, want fee=%d net=%d", tier, grossCents, got.FeeCents, got.NetCents, expectedFee, expectedNet)
	}
	if len(got.SharesCents) != len(weights) {
		t.Fatalf("tier %q gross %d: got %d shares, want %d", tier, grossCents, len(got.SharesCents), len(weights))
	}
	var totalWeight int64
	for _, w := range weights {
		totalWeight += w
	}
	var baseSum int64
	var shareSum int64
	for i, w := range weights {
		baseSum += (expectedNet * w) / totalWeight
		shareSum += got.SharesCents[i]
	}
	rem := expectedNet - baseSum
	for i, w := range weights {
		expectedShare := (expectedNet * w) / totalWeight
		if int64(i) < rem {
			expectedShare++
		}
		if got.SharesCents[i] != expectedShare {
			t.Fatalf("tier %q gross %d share[%d]: got %d, want %d", tier, grossCents, i, got.SharesCents[i], expectedShare)
		}
	}
	if got.FeeCents+shareSum != grossCents {
		t.Fatalf("tier %q gross %d: fee %d + shares %d != gross %d", tier, grossCents, got.FeeCents, shareSum, grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []tierBpsCase{
		{tier: TierRetail, bps: 35},
		{tier: TierPlus, bps: 20},
		{tier: TierPrime, bps: 10},
		{tier: TierSovereign, bps: 3},
		{tier: TierInternal, bps: 0},
	}
	grossCases := []int64{0, 1, 99, 10_000, 123_457}
	weightCases := [][]int64{
		{1},
		{1, 1, 1},
		{1, 2, 3},
		{7, 11, 13, 17},
	}
	for _, tc := range tiers {
		for _, gross := range grossCases {
			for _, weights := range weightCases {
				assertValidSplit(t, gross, tc.tier, tc.bps, weights)
			}
		}
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []invalidSplitCase{
		{name: "negative_gross_one", grossCents: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "negative_gross_large", grossCents: -10_000, tier: TierInternal, weights: []int64{1}},
		{name: "empty_tier", grossCents: 1_000, tier: FeeTier(""), weights: []int64{1}},
		{name: "unknown_tier", grossCents: 1_000, tier: FeeTier("vip"), weights: []int64{1, 2}},
		{name: "nil_weights", grossCents: 1_000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 1_000, tier: TierPrime, weights: []int64{}},
		{name: "zero_weight", grossCents: 1_000, tier: TierSovereign, weights: []int64{2, 0, 1}},
		{name: "negative_weight", grossCents: 1_000, tier: TierRetail, weights: []int64{2, -3, 1}},
	}
	for _, tc := range cases {
		alloc, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected error, got alloc=%+v", tc.name, alloc)
		}
	}
}
