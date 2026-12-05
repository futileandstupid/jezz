package bpssplit

import "testing"

type tierCase struct {
	tier FeeTier
	bps  int64
}

func assertSplitConserves(t *testing.T, gross int64, tier FeeTier, bps int64, weights []int64) {
	t.Helper()
	got, err := AllocateBpsSplit(gross, tier, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", gross, tier, weights, err)
	}
	wantFee := (gross * bps) / 10000
	if got.FeeCents != wantFee {
		t.Fatalf("FeeCents = %d, want %d (gross=%d tier=%q)", got.FeeCents, wantFee, gross, tier)
	}
	wantNet := gross - wantFee
	if got.NetCents != wantNet {
		t.Fatalf("NetCents = %d, want %d", got.NetCents, wantNet)
	}
	if len(got.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
	}
	var weightSum int64
	for _, w := range weights {
		weightSum += w
	}
	var baseSum int64
	for _, w := range weights {
		baseSum += (wantNet * w) / weightSum
	}
	rem := wantNet - baseSum
	var shareSum int64
	for i, w := range weights {
		wantShare := (wantNet * w) / weightSum
		if int64(i) < rem {
			wantShare++
		}
		if got.SharesCents[i] != wantShare {
			t.Fatalf("SharesCents[%d] = %d, want %d (gross=%d rem=%d)", i, got.SharesCents[i], wantShare, gross, rem)
		}
		shareSum += got.SharesCents[i]
	}
	if got.FeeCents+shareSum != gross {
		t.Fatalf("FeeCents + sum(SharesCents) = %d, want %d", got.FeeCents+shareSum, gross)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []tierCase{
		{tier: TierRetail, bps: 35},
		{tier: TierPlus, bps: 20},
		{tier: TierPrime, bps: 10},
		{tier: TierSovereign, bps: 3},
		{tier: TierInternal, bps: 0},
	}
	weightSets := [][]int64{
		{1},
		{1, 1, 1},
		{2, 3, 5},
		{10, 20, 30, 40},
	}
	grossCases := []int64{0, 1, 99, 1000, 10001, 1234567}
	for _, tc := range tiers {
		for _, gross := range grossCases {
			for _, weights := range weightSets {
				assertSplitConserves(t, gross, tc.tier, tc.bps, weights)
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
		{name: "negative gross", gross: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "unknown tier", gross: 1000, tier: FeeTier("enterprise"), weights: []int64{1, 2}},
		{name: "empty tier", gross: 1000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil weights", gross: 1000, tier: TierPlus, weights: nil},
		{name: "empty weights", gross: 1000, tier: TierPlus, weights: []int64{}},
		{name: "zero weight", gross: 1000, tier: TierPrime, weights: []int64{1, 0, 2}},
		{name: "negative weight", gross: 1000, tier: TierSovereign, weights: []int64{3, -1}},
	}
	for _, tc := range cases {
		if _, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights); err == nil {
			t.Fatalf("%s: expected non-nil error, got nil", tc.name)
		}
	}
}
