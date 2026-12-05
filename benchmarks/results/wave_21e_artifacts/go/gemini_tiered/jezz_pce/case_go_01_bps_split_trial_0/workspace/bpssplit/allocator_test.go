package bpssplit

import "testing"

func sumInt64(vals []int64) int64 {
	var total int64
	for _, v := range vals {
		total += v
	}
	return total
}

func assertSplitCase(t *testing.T, grossCents int64, tier FeeTier, bps int64, weights []int64) {
	t.Helper()
	got, err := AllocateBpsSplit(grossCents, tier, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", grossCents, tier, weights, err)
	}
	wantFee := (grossCents * bps) / BpsDenominator
	wantNet := grossCents - wantFee
	if got.FeeCents != wantFee {
		t.Fatalf("FeeCents = %d, want %d", got.FeeCents, wantFee)
	}
	if got.NetCents != wantNet {
		t.Fatalf("NetCents = %d, want %d", got.NetCents, wantNet)
	}
	if len(got.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
	}
	totalWeight := sumInt64(weights)
	var baseSum int64
	bases := make([]int64, len(weights))
	for i, w := range weights {
		bases[i] = (wantNet * w) / totalWeight
		baseSum += bases[i]
	}
	rem := wantNet - baseSum
	for i := range weights {
		wantShare := bases[i]
		if int64(i) < rem {
			wantShare++
		}
		if got.SharesCents[i] != wantShare {
			t.Fatalf("SharesCents[%d] = %d, want %d (rem=%d)", i, got.SharesCents[i], wantShare, rem)
		}
	}
	if got.FeeCents+sumInt64(got.SharesCents) != grossCents {
		t.Fatalf("conservation failed: %d + %d != %d", got.FeeCents, sumInt64(got.SharesCents), grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []struct {
		tier FeeTier
		bps  int64
	}{
		{TierRetail, BpsRetail},
		{TierPlus, BpsPlus},
		{TierPrime, BpsPrime},
		{TierSovereign, BpsSovereign},
		{TierInternal, BpsInternal},
	}
	grossCases := []int64{0, 1, 99, 100, 1_000, 10_003, 999_999}
	weightCases := [][]int64{
		{1},
		{1, 1, 1},
		{1, 2, 3},
		{5, 3, 2, 1},
	}
	for _, tc := range tiers {
		for _, gross := range grossCases {
			for _, weights := range weightCases {
				assertSplitCase(t, gross, tc.tier, tc.bps, weights)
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
		{"negative gross", -1, TierRetail, []int64{1, 1}},
		{"unknown tier", 1000, FeeTier("vip"), []int64{1, 1}},
		{"empty tier", 1000, FeeTier(""), []int64{1, 1}},
		{"nil weights", 1000, TierPlus, nil},
		{"empty weights", 1000, TierPrime, []int64{}},
		{"zero weight", 1000, TierSovereign, []int64{1, 0, 2}},
		{"negative weight", 1000, TierInternal, []int64{3, -1}},
	}
	for _, tc := range cases {
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected non-nil error, got nil", tc.name)
		}
	}
}
