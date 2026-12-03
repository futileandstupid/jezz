package bpssplit

import (
	"slices"
	"testing"
)

func sumInts(vals []int64) int64 {
	var total int64
	for _, v := range vals {
		total += v
	}
	return total
}

func TestAllocateBpsSplit_Scenarios(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		wantFee    int64
		wantNet    int64
		wantShares []int64
	}{
		{
			name:       "retail fee with prefix remainder",
			grossCents: 10000,
			tier:       TierRetail,
			weights:    []int64{1, 1},
			wantFee:    35,
			wantNet:    9965,
			wantShares: []int64{4983, 4982},
		},
		{
			name:       "plus fee even split zero remainder",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{1, 1},
			wantFee:    20,
			wantNet:    9980,
			wantShares: []int64{4990, 4990},
		},
		{
			name:       "prime fee 10 bps",
			grossCents: 10000,
			tier:       TierPrime,
			weights:    []int64{1, 2, 1},
			wantFee:    10,
			wantNet:    9990,
			wantShares: []int64{2498, 4995, 2497},
		},
		{
			name:       "sovereign fee 3-way split with prefix remainder",
			grossCents: 10000,
			tier:       TierSovereign,
			weights:    []int64{1, 1, 1},
			wantFee:    3,
			wantNet:    9997,
			wantShares: []int64{3333, 3332, 3332},
		},
		{
			name:       "internal tier zero fee",
			grossCents: 505,
			tier:       TierInternal,
			weights:    []int64{2, 3},
			wantFee:    0,
			wantNet:    505,
			wantShares: []int64{202, 303},
		},
		{
			name:       "zero gross amount",
			grossCents: 0,
			tier:       TierRetail,
			weights:    []int64{10, 20, 30},
			wantFee:    0,
			wantNet:    0,
			wantShares: []int64{0, 0, 0},
		},
		{
			name:       "single recipient",
			grossCents: 12345,
			tier:       TierPrime,
			weights:    []int64{7},
			wantFee:    12,
			wantNet:    12333,
			wantShares: []int64{12333},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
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
			if got.FeeCents+sumInts(got.SharesCents) != tc.grossCents {
				t.Errorf("conservation failed: fee(%d) + shares(%d) != gross(%d)",
					got.FeeCents, sumInts(got.SharesCents), tc.grossCents)
			}
		})
	}
}

func TestAllocateBpsSplit_ValidationErrors(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{
			name:       "negative gross -1",
			grossCents: -1,
			tier:       TierRetail,
			weights:    []int64{1},
		},
		{
			name:       "negative gross -100",
			grossCents: -100,
			tier:       TierInternal,
			weights:    []int64{1, 2},
		},
		{
			name:       "unknown tier vip",
			grossCents: 1000,
			tier:       FeeTier("vip"),
			weights:    []int64{1, 2},
		},
		{
			name:       "empty tier",
			grossCents: 1000,
			tier:       FeeTier(""),
			weights:    []int64{1, 2},
		},
		{
			name:       "nil weights",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    nil,
		},
		{
			name:       "empty weights",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    []int64{},
		},
		{
			name:       "zero weight element",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    []int64{3, 0, 2},
		},
		{
			name:       "negative weight element",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    []int64{3, -1},
		},
		{
			name:       "single zero weight",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    []int64{0},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("AllocateBpsSplit() expected error, got nil (result: %+v)", got)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Errorf("expected zero-value SplitAllocation on error, got %+v", got)
			}
		})
	}
}

func TestAllocateBpsSplit_ConservationMatrix(t *testing.T) {
	grossAmounts := []int64{0, 1, 7, 99, 100, 999, 1000, 10001, 999999}
	tiers := []FeeTier{TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal}
	weightSets := [][]int64{
		{1},
		{1, 1},
		{1, 1, 1},
		{3, 5, 7, 11},
		{100, 1, 1, 1, 1},
	}

	for _, gross := range grossAmounts {
		for _, tier := range tiers {
			for _, weights := range weightSets {
				alloc, err := AllocateBpsSplit(gross, tier, weights)
				if err != nil {
					t.Fatalf("unexpected error for gross=%d tier=%s weights=%v: %v",
						gross, tier, weights, err)
				}
				if len(alloc.SharesCents) != len(weights) {
					t.Fatalf("len(SharesCents)=%d, want %d", len(alloc.SharesCents), len(weights))
				}
				sharesSum := sumInts(alloc.SharesCents)
				if sharesSum != alloc.NetCents {
					t.Errorf("sum(SharesCents)=%d != NetCents=%d (gross=%d tier=%s weights=%v)",
						sharesSum, alloc.NetCents, gross, tier, weights)
				}
				if alloc.FeeCents+sharesSum != gross {
					t.Errorf("FeeCents(%d)+sum(SharesCents)(%d) != gross(%d) (tier=%s weights=%v)",
						alloc.FeeCents, sharesSum, gross, tier, weights)
				}
			}
		}
	}
}
