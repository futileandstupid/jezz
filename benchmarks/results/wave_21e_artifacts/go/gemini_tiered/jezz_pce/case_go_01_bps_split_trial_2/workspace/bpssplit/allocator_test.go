package bpssplit

import "testing"

type splitCase struct {
	name       string
	grossCents int64
	tier       FeeTier
	bps        int64
	weights    []int64
}

func assertSplitConserves(t *testing.T, tc splitCase) {
	t.Helper()
	got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
	if err != nil {
		t.Fatalf("%s: unexpected error: %v", tc.name, err)
	}
	wantFee := (tc.grossCents * tc.bps) / BpsDenominator
	if got.FeeCents != wantFee {
		t.Fatalf("%s: FeeCents = %d, want %d", tc.name, got.FeeCents, wantFee)
	}
	wantNet := tc.grossCents - wantFee
	if got.NetCents != wantNet {
		t.Fatalf("%s: NetCents = %d, want %d", tc.name, got.NetCents, wantNet)
	}
	if len(got.SharesCents) != len(tc.weights) {
		t.Fatalf("%s: len(SharesCents) = %d, want %d", tc.name, len(got.SharesCents), len(tc.weights))
	}
	var weightSum int64
	for _, w := range tc.weights {
		weightSum += w
	}
	var baseSum int64
	for _, w := range tc.weights {
		baseSum += (wantNet * w) / weightSum
	}
	rem := wantNet - baseSum
	var shareSum int64
	for i, w := range tc.weights {
		wantShare := (wantNet * w) / weightSum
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
	cases := []splitCase{
		{name: "retail_remainder_prefix", grossCents: 100_000, tier: TierRetail, bps: BpsRetail, weights: []int64{1, 1, 1}},
		{name: "plus_weighted_split", grossCents: 25_007, tier: TierPlus, bps: BpsPlus, weights: []int64{3, 2, 5}},
		{name: "prime_single_recipient", grossCents: 99_999, tier: TierPrime, bps: BpsPrime, weights: []int64{7}},
		{name: "sovereign_small_gross", grossCents: 1_003, tier: TierSovereign, bps: BpsSovereign, weights: []int64{2, 3, 4, 5}},
		{name: "internal_zero_fee", grossCents: 10, tier: TierInternal, bps: BpsInternal, weights: []int64{1, 2, 4}},
		{name: "zero_gross", grossCents: 0, tier: TierRetail, bps: BpsRetail, weights: []int64{5, 10}},
	}
	for _, tc := range cases {
		assertSplitConserves(t, tc)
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
		{name: "nil_weights", grossCents: 1000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 1000, tier: TierPrime, weights: []int64{}},
		{name: "zero_weight", grossCents: 1000, tier: TierSovereign, weights: []int64{2, 0, 3}},
		{name: "negative_weight", grossCents: 1000, tier: TierInternal, weights: []int64{2, -5}},
	}
	for _, tc := range cases {
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected non-nil error, got nil", tc.name)
		}
	}
}
