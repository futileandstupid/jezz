package bpssplit

import "testing"

func assertSingleBpsSplit(t *testing.T, grossCents int64, tier FeeTier, bps int64, weights []int64) {
	t.Helper()
	alloc, err := AllocateBpsSplit(grossCents, tier, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", grossCents, tier, weights, err)
	}
	if err := alloc.Validate(); err != nil {
		t.Fatalf("alloc.Validate() unexpected error: %v", err)
	}
	expectedFee := (grossCents * bps) / 10000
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
	var totalWeight int64
	for _, w := range weights {
		totalWeight += w
	}
	var sumBase int64
	for _, w := range weights {
		sumBase += (expectedNet * w) / totalWeight
	}
	rem := expectedNet - sumBase
	var shareSum int64
	for idx, w := range weights {
		expectedShare := (expectedNet * w) / totalWeight
		if int64(idx) < rem {
			expectedShare++
		}
		if alloc.SharesCents[idx] != expectedShare {
			t.Fatalf("SharesCents[%d] = %d, want %d (net=%d, rem=%d)", idx, alloc.SharesCents[idx], expectedShare, expectedNet, rem)
		}
		shareSum += alloc.SharesCents[idx]
	}
	if alloc.FeeCents+shareSum != grossCents {
		t.Fatalf("FeeCents (%d) + sum(SharesCents) (%d) != grossCents (%d)", alloc.FeeCents, shareSum, grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []struct {
		tier FeeTier
		bps  int64
	}{
		{tier: TierRetail, bps: 35},
		{tier: TierPlus, bps: 20},
		{tier: TierPrime, bps: 10},
		{tier: TierSovereign, bps: 3},
		{tier: TierInternal, bps: 0},
	}
	grossCases := []int64{0, 1, 99, 100, 1000, 10000, 123456, 1000000}
	weightCases := [][]int64{
		{1},
		{1, 1, 1},
		{1, 2, 3},
		{7, 13, 29, 51},
	}
	for _, tc := range tiers {
		for _, gross := range grossCases {
			for _, weights := range weightCases {
				assertSingleBpsSplit(t, gross, tc.tier, tc.bps, weights)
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
		{name: "negative gross minus one", grossCents: -1, tier: TierRetail, weights: []int64{1}},
		{name: "negative gross large", grossCents: -10000, tier: TierInternal, weights: []int64{1, 2}},
		{name: "empty tier", grossCents: 1000, tier: FeeTier(""), weights: []int64{1}},
		{name: "unknown tier", grossCents: 1000, tier: FeeTier("vip"), weights: []int64{1, 2}},
		{name: "nil weights", grossCents: 1000, tier: TierPlus, weights: nil},
		{name: "empty weights", grossCents: 1000, tier: TierPrime, weights: []int64{}},
		{name: "zero single weight", grossCents: 1000, tier: TierSovereign, weights: []int64{0}},
		{name: "zero weight in slice", grossCents: 1000, tier: TierRetail, weights: []int64{2, 0, 3}},
		{name: "negative weight in slice", grossCents: 1000, tier: TierRetail, weights: []int64{2, -1, 3}},
	}
	for _, tc := range cases {
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected error from AllocateBpsSplit, got nil", tc.name)
		}
	}
}
