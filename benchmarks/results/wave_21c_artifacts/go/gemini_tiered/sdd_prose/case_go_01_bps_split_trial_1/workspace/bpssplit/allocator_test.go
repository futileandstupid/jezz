package bpssplit

import (
	"slices"
	"testing"
)

func sumInt64(vals []int64) int64 {
	var total int64
	for _, v := range vals {
		total += v
	}
	return total
}

func TestAllocateBpsSplit_AllTiers(t *testing.T) {
	const gross int64 = 100_000
	weights := []int64{1}

	cases := []struct {
		name    string
		tier    FeeTier
		wantFee int64
	}{
		{name: "retail", tier: TierRetail, wantFee: 350},
		{name: "plus", tier: TierPlus, wantFee: 200},
		{name: "prime", tier: TierPrime, wantFee: 100},
		{name: "sovereign", tier: TierSovereign, wantFee: 30},
		{name: "internal", tier: TierInternal, wantFee: 0},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(gross, tc.tier, weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			wantNet := gross - tc.wantFee
			if got.FeeCents != tc.wantFee {
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != wantNet {
				t.Errorf("NetCents = %d, want %d", got.NetCents, wantNet)
			}
			wantShares := []int64{wantNet}
			if !slices.Equal(got.SharesCents, wantShares) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, wantShares)
			}
		})
	}
}

func TestAllocateBpsSplit_SplitsAndRemainders(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		wantFee    int64
		wantNet    int64
		wantShares []int64
	}{
		{
			name:       "retail equal 3-way with remainder 2",
			grossCents: 10_000,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			wantFee:    35,
			wantNet:    9965,
			wantShares: []int64{3322, 3322, 3321},
		},
		{
			name:       "internal uneven weights with remainder 1",
			grossCents: 1_000,
			tier:       TierInternal,
			weights:    []int64{1, 2, 3},
			wantFee:    0,
			wantNet:    1_000,
			wantShares: []int64{167, 333, 500},
		},
		{
			name:       "exact division zero remainder",
			grossCents: 1_000,
			tier:       TierInternal,
			weights:    []int64{1, 3},
			wantFee:    0,
			wantNet:    1_000,
			wantShares: []int64{250, 750},
		},
		{
			name:       "small gross fee truncates to zero",
			grossCents: 10,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			wantFee:    0,
			wantNet:    10,
			wantShares: []int64{4, 3, 3},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got.FeeCents != tc.wantFee {
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != tc.wantNet {
				t.Errorf("NetCents = %d, want %d", got.NetCents, tc.wantNet)
			}
			if !slices.Equal(got.SharesCents, tc.wantShares) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, tc.wantShares)
			}
			if got.FeeCents+sumInt64(got.SharesCents) != tc.grossCents {
				t.Errorf("conservation violated: fee=%d + sum(shares)=%d != gross=%d",
					got.FeeCents, sumInt64(got.SharesCents), tc.grossCents)
			}
		})
	}
}

func TestAllocateBpsSplit_ZeroGross(t *testing.T) {
	got, err := AllocateBpsSplit(0, TierPrime, []int64{2, 5})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got.FeeCents != 0 {
		t.Errorf("FeeCents = %d, want 0", got.FeeCents)
	}
	if got.NetCents != 0 {
		t.Errorf("NetCents = %d, want 0", got.NetCents)
	}
	wantShares := []int64{0, 0}
	if !slices.Equal(got.SharesCents, wantShares) {
		t.Errorf("SharesCents = %v, want %v", got.SharesCents, wantShares)
	}
}

func TestAllocateBpsSplit_DoesNotMutateWeights(t *testing.T) {
	weights := []int64{3, 5, 7, 11}
	snapshot := slices.Clone(weights)

	_, err := AllocateBpsSplit(12_345, TierPlus, weights)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !slices.Equal(weights, snapshot) {
		t.Errorf("weights mutated: got %v, want %v", weights, snapshot)
	}
}

func TestAllocateBpsSplit_ConservationInvariant(t *testing.T) {
	grossValues := []int64{0, 1, 7, 99, 1_000, 10_000, 999_999}
	tiers := []FeeTier{TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal}
	weightSets := [][]int64{
		{1},
		{1, 1},
		{1, 2, 3},
		{5, 10, 15, 20, 50},
		{7, 13, 19, 23, 29, 31},
	}

	for _, gross := range grossValues {
		for _, tier := range tiers {
			for _, weights := range weightSets {
				got, err := AllocateBpsSplit(gross, tier, weights)
				if err != nil {
					t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", gross, tier, weights, err)
				}
				if len(got.SharesCents) != len(weights) {
					t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
				}
				shareSum := sumInt64(got.SharesCents)
				if shareSum != got.NetCents {
					t.Errorf("gross=%d tier=%q weights=%v: sum(SharesCents)=%d != NetCents=%d",
						gross, tier, weights, shareSum, got.NetCents)
				}
				if got.FeeCents+shareSum != gross {
					t.Errorf("gross=%d tier=%q weights=%v: FeeCents(%d)+sum(SharesCents)(%d) != %d",
						gross, tier, weights, got.FeeCents, shareSum, gross)
				}
			}
		}
	}
}

func TestAllocateBpsSplit_ValidationErrors(t *testing.T) {
	cases := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{name: "negative gross -1", grossCents: -1, tier: TierRetail, weights: []int64{1}},
		{name: "negative gross -10000", grossCents: -10_000, tier: TierPlus, weights: []int64{1, 2}},
		{name: "unknown tier enterprise", grossCents: 1_000, tier: FeeTier("enterprise"), weights: []int64{1}},
		{name: "empty tier", grossCents: 1_000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil weights", grossCents: 1_000, tier: TierPlus, weights: nil},
		{name: "empty weights", grossCents: 1_000, tier: TierPlus, weights: []int64{}},
		{name: "zero weight", grossCents: 1_000, tier: TierSovereign, weights: []int64{3, 0, 2}},
		{name: "negative weight", grossCents: 1_000, tier: TierSovereign, weights: []int64{3, -1}},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("expected error, got nil (result=%+v)", got)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Errorf("expected zero-value SplitAllocation, got %+v", got)
			}
		})
	}
}
