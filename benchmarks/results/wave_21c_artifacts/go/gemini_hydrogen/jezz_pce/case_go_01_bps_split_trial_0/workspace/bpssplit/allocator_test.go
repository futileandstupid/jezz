package bpssplit

import "testing"

type bpsSplitCase struct {
	name       string
	grossCents int64
	tier       FeeTier
	bps        int64
	weights    []int64
}

func verifyBpsSplitCase(t *testing.T, tc bpsSplitCase) {
	t.Helper()
	got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
	if err != nil {
		t.Fatalf("%s: unexpected error: %v", tc.name, err)
	}
	wantFee := (tc.grossCents * tc.bps) / 10_000
	wantNet := tc.grossCents - wantFee
	if got.FeeCents != wantFee || got.NetCents != wantNet {
		t.Fatalf("%s: got fee=%d net=%d, want fee=%d net=%d", tc.name, got.FeeCents, got.NetCents, wantFee, wantNet)
	}
	if len(got.SharesCents) != len(tc.weights) {
		t.Fatalf("%s: got %d shares, want %d", tc.name, len(got.SharesCents), len(tc.weights))
	}
	var totalWeights int64
	for _, w := range tc.weights {
		totalWeights += w
	}
	var baseSum int64
	bases := make([]int64, len(tc.weights))
	for i, w := range tc.weights {
		bases[i] = (wantNet * w) / totalWeights
		baseSum += bases[i]
	}
	rem := wantNet - baseSum
	var shareSum int64
	for i, share := range got.SharesCents {
		wantShare := bases[i]
		if int64(i) < rem {
			wantShare++
		}
		if share != wantShare {
			t.Fatalf("%s: share[%d]=%d, want %d", tc.name, i, share, wantShare)
		}
		shareSum += share
	}
	if got.FeeCents+shareSum != tc.grossCents {
		t.Fatalf("%s: conservation failed: fee(%d)+shares(%d) != gross(%d)", tc.name, got.FeeCents, shareSum, tc.grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []bpsSplitCase{
		{name: "retail_remainder_prefix", grossCents: 10000, tier: TierRetail, bps: 35, weights: []int64{1, 1, 1}},
		{name: "plus_unequal_weights", grossCents: 25005, tier: TierPlus, bps: 20, weights: []int64{2, 3, 5}},
		{name: "prime_single_weight", grossCents: 123456, tier: TierPrime, bps: 10, weights: []int64{7}},
		{name: "sovereign_prefix_two", grossCents: 10005, tier: TierSovereign, bps: 3, weights: []int64{1, 1, 1, 1}},
		{name: "internal_zero_fee", grossCents: 1000, tier: TierInternal, bps: 0, weights: []int64{1, 1, 1}},
		{name: "zero_gross_cents", grossCents: 0, tier: TierRetail, bps: 35, weights: []int64{3, 5}},
	}
	for _, tc := range cases {
		verifyBpsSplitCase(t, tc)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{name: "negative_gross", grossCents: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "unknown_tier", grossCents: 1000, tier: FeeTier("vip"), weights: []int64{1, 2}},
		{name: "empty_tier", grossCents: 1000, tier: FeeTier(""), weights: []int64{1}},
		{name: "empty_weights", grossCents: 1000, tier: TierPlus, weights: []int64{}},
		{name: "nil_weights", grossCents: 1000, tier: TierPrime, weights: nil},
		{name: "zero_weight", grossCents: 1000, tier: TierSovereign, weights: []int64{2, 0, 3}},
		{name: "negative_weight", grossCents: 1000, tier: TierInternal, weights: []int64{2, -1}},
	}
	for _, tc := range cases {
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected error, got nil", tc.name)
		}
	}
}
