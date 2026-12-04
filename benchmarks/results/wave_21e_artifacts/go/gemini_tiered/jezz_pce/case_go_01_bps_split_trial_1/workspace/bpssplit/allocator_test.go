package bpssplit

import "testing"

func assertBpsSplitCase(t *testing.T, name string, grossCents int64, tier FeeTier, bps int64, weights []int64) {
	t.Helper()
	alloc, err := AllocateBpsSplit(grossCents, tier, weights)
	if err != nil {
		t.Fatalf("%s: unexpected error: %v", name, err)
	}
	if err := alloc.Validate(); err != nil {
		t.Fatalf("%s: invalid allocation: %v", name, err)
	}
	wantFee := (grossCents * bps) / BpsDenominator
	if alloc.FeeCents != wantFee {
		t.Fatalf("%s: FeeCents = %d, want %d", name, alloc.FeeCents, wantFee)
	}
	wantNet := grossCents - wantFee
	if alloc.NetCents != wantNet {
		t.Fatalf("%s: NetCents = %d, want %d", name, alloc.NetCents, wantNet)
	}
	if len(alloc.SharesCents) != len(weights) {
		t.Fatalf("%s: len(SharesCents) = %d, want %d", name, len(alloc.SharesCents), len(weights))
	}
	var totalWeight int64
	for i := range weights {
		totalWeight += weights[i]
	}
	var baseSum int64
	for i := range weights {
		baseSum += (wantNet * weights[i]) / totalWeight
	}
	rem := wantNet - baseSum
	var shareSum int64
	for i := range weights {
		wantShare := (wantNet * weights[i]) / totalWeight
		if int64(i) < rem {
			wantShare++
		}
		if alloc.SharesCents[i] != wantShare {
			t.Fatalf("%s: SharesCents[%d] = %d, want %d", name, i, alloc.SharesCents[i], wantShare)
		}
		shareSum += alloc.SharesCents[i]
	}
	if alloc.FeeCents+shareSum != grossCents {
		t.Fatalf("%s: FeeCents + sum(SharesCents) = %d, want %d", name, alloc.FeeCents+shareSum, grossCents)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		bps        int64
		weights    []int64
	}{
		{name: "retail_remainder_prefix", grossCents: 10_000, tier: TierRetail, bps: BpsRetail, weights: []int64{1, 1, 1}},
		{name: "plus_unequal_weights", grossCents: 250_000, tier: TierPlus, bps: BpsPlus, weights: []int64{2, 3, 5}},
		{name: "prime_prime_weights", grossCents: 1_000_000, tier: TierPrime, bps: BpsPrime, weights: []int64{2, 3, 5, 7}},
		{name: "sovereign_single_weight", grossCents: 99_999, tier: TierSovereign, bps: BpsSovereign, weights: []int64{5}},
		{name: "internal_zero_fee", grossCents: 100, tier: TierInternal, bps: BpsInternal, weights: []int64{1, 2, 3, 4}},
		{name: "zero_gross_cents", grossCents: 0, tier: TierRetail, bps: BpsRetail, weights: []int64{3, 7}},
		{name: "small_gross_single_cent", grossCents: 1, tier: TierRetail, bps: BpsRetail, weights: []int64{1, 1}},
	}
	for i := range cases {
		tc := cases[i]
		assertBpsSplitCase(t, tc.name, tc.grossCents, tc.tier, tc.bps, tc.weights)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{name: "negative_gross_one", grossCents: -1, tier: TierRetail, weights: []int64{1, 2}},
		{name: "negative_gross_large", grossCents: -10_000, tier: TierInternal, weights: []int64{1}},
		{name: "unknown_tier_gold", grossCents: 10_000, tier: FeeTier("gold"), weights: []int64{1, 2}},
		{name: "empty_tier", grossCents: 10_000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil_weights", grossCents: 10_000, tier: TierPlus, weights: nil},
		{name: "empty_weights", grossCents: 10_000, tier: TierPrime, weights: []int64{}},
		{name: "zero_weight_only", grossCents: 10_000, tier: TierSovereign, weights: []int64{0}},
		{name: "zero_weight_in_slice", grossCents: 10_000, tier: TierRetail, weights: []int64{1, 0, 2}},
		{name: "negative_weight", grossCents: 10_000, tier: TierPlus, weights: []int64{3, -5}},
	}
	for i := range cases {
		tc := cases[i]
		_, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("%s: expected error for invalid input, got nil", tc.name)
		}
	}
}
