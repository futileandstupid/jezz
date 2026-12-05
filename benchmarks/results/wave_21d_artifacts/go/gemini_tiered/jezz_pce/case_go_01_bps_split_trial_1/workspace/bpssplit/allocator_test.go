package bpssplit

import "testing"

type tierCase struct {
	tier FeeTier
	bps  int64
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []tierCase{
		{tier: TierRetail, bps: 35},
		{tier: TierPlus, bps: 20},
		{tier: TierPrime, bps: 10},
		{tier: TierSovereign, bps: 3},
		{tier: TierInternal, bps: 0},
	}
	grossCases := []int64{0, 1, 999, 10000, 123456}
	weightCases := [][]int64{{1}, {1, 1}, {1, 2, 3}, {7, 13, 29, 51}}

	for _, tc := range tiers {
		for _, gross := range grossCases {
			for _, weights := range weightCases {
				assertBpsSplitCase(t, tc, gross, weights)
			}
		}
	}
}

func assertBpsSplitCase(t *testing.T, tc tierCase, gross int64, weights []int64) {
	t.Helper()
	got, err := AllocateBpsSplit(gross, tc.tier, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", gross, tc.tier, weights, err)
	}
	wantFee := (gross * tc.bps) / 10000
	if got.FeeCents != wantFee {
		t.Fatalf("tier %q gross %d: FeeCents = %d, want %d", tc.tier, gross, got.FeeCents, wantFee)
	}
	wantNet := gross - wantFee
	if got.NetCents != wantNet {
		t.Fatalf("tier %q gross %d: NetCents = %d, want %d", tc.tier, gross, got.NetCents, wantNet)
	}
	if len(got.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
	}
	assertSharesExact(t, got, gross, wantNet, weights)
}

func assertSharesExact(t *testing.T, got SplitAllocation, gross int64, wantNet int64, weights []int64) {
	t.Helper()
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
			t.Fatalf("SharesCents[%d] = %d, want %d", i, got.SharesCents[i], wantShare)
		}
		shareSum += got.SharesCents[i]
	}
	if got.FeeCents+shareSum != gross {
		t.Fatalf("FeeCents(%d) + sum(SharesCents)(%d) = %d, want %d", got.FeeCents, shareSum, got.FeeCents+shareSum, gross)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	invalidCases := []struct {
		name    string
		gross   int64
		tier    FeeTier
		weights []int64
	}{
		{name: "negative gross", gross: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "unknown tier", gross: 10000, tier: FeeTier("vip"), weights: []int64{1, 2}},
		{name: "empty tier", gross: 10000, tier: FeeTier(""), weights: []int64{1}},
		{name: "empty weights", gross: 10000, tier: TierPlus, weights: []int64{}},
		{name: "nil weights", gross: 10000, tier: TierPlus, weights: nil},
		{name: "zero weight", gross: 10000, tier: TierPrime, weights: []int64{1, 0, 2}},
		{name: "negative weight", gross: 10000, tier: TierSovereign, weights: []int64{3, -5}},
	}

	for _, tc := range invalidCases {
		if _, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights); err == nil {
			t.Fatalf("case %q: expected non-nil error, got nil", tc.name)
		}
	}
}
