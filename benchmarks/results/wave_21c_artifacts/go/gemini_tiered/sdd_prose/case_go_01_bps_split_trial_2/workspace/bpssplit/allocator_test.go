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

func TestAllocateBpsSplit_ValidCases(t *testing.T) {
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
			name:       "retail tier with remainder 2 across 3 equal weights",
			grossCents: 10000,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			wantFee:    35,
			wantNet:    9965,
			wantShares: []int64{3322, 3322, 3321},
		},
		{
			name:       "plus tier exact split",
			grossCents: 100000,
			tier:       TierPlus,
			weights:    []int64{3, 7},
			wantFee:    200,
			wantNet:    99800,
			wantShares: []int64{29940, 69860},
		},
		{
			name:       "prime tier exact split",
			grossCents: 100000,
			tier:       TierPrime,
			weights:    []int64{3, 7},
			wantFee:    100,
			wantNet:    99900,
			wantShares: []int64{29970, 69930},
		},
		{
			name:       "sovereign tier exact split",
			grossCents: 100000,
			tier:       TierSovereign,
			weights:    []int64{3, 7},
			wantFee:    30,
			wantNet:    99970,
			wantShares: []int64{29991, 69979},
		},
		{
			name:       "internal tier zero fee",
			grossCents: 100000,
			tier:       TierInternal,
			weights:    []int64{3, 7},
			wantFee:    0,
			wantNet:    100000,
			wantShares: []int64{30000, 70000},
		},
		{
			name:       "zero gross amount",
			grossCents: 0,
			tier:       TierRetail,
			weights:    []int64{2, 5},
			wantFee:    0,
			wantNet:    0,
			wantShares: []int64{0, 0},
		},
		{
			name:       "small gross truncates fee to zero",
			grossCents: 100,
			tier:       TierRetail,
			weights:    []int64{1, 2},
			wantFee:    0,
			wantNet:    100,
			wantShares: []int64{34, 66},
		},
		{
			name:       "single recipient split",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    []int64{42},
			wantFee:    2,
			wantNet:    998,
			wantShares: []int64{998},
		},
		{
			name:       "prefix remainder 0",
			grossCents: 12,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1},
			wantFee:    0,
			wantNet:    12,
			wantShares: []int64{3, 3, 3, 3},
		},
		{
			name:       "prefix remainder 1",
			grossCents: 13,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1},
			wantFee:    0,
			wantNet:    13,
			wantShares: []int64{4, 3, 3, 3},
		},
		{
			name:       "prefix remainder n-1",
			grossCents: 15,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1},
			wantFee:    0,
			wantNet:    15,
			wantShares: []int64{4, 4, 4, 3},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			origWeights := slices.Clone(tc.weights)

			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
			}

			if !slices.Equal(tc.weights, origWeights) {
				t.Fatalf("weights mutated: got %v, want %v", tc.weights, origWeights)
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

			// Cent conservation invariants (REQ-005).
			if len(got.SharesCents) != len(tc.weights) {
				t.Errorf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(tc.weights))
			}
			sharesSum := sumInt64(got.SharesCents)
			if sharesSum != got.NetCents {
				t.Errorf("sum(SharesCents) = %d, want NetCents %d", sharesSum, got.NetCents)
			}
			if got.FeeCents+sharesSum != tc.grossCents {
				t.Errorf("FeeCents + sum(SharesCents) = %d, want grossCents %d", got.FeeCents+sharesSum, tc.grossCents)
			}
		})
	}
}

func TestAllocateBpsSplit_InvalidInputs(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{
			name:       "negative gross -1",
			grossCents: -1,
			tier:       TierPlus,
			weights:    []int64{1},
		},
		{
			name:       "negative gross -10000",
			grossCents: -10000,
			tier:       TierRetail,
			weights:    []int64{1, 2},
		},
		{
			name:       "unknown tier",
			grossCents: 1000,
			tier:       FeeTier("enterprise"),
			weights:    []int64{1},
		},
		{
			name:       "empty tier",
			grossCents: 1000,
			tier:       FeeTier(""),
			weights:    []int64{1},
		},
		{
			name:       "nil weights",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    nil,
		},
		{
			name:       "empty weights",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    []int64{},
		},
		{
			name:       "zero weight element",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    []int64{5, 0},
		},
		{
			name:       "negative weight element",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    []int64{5, -2},
		},
		{
			name:       "single negative weight",
			grossCents: 1000,
			tier:       TierInternal,
			weights:    []int64{-1},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("AllocateBpsSplit() expected error, got nil (result: %+v)", got)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Errorf("expected zero SplitAllocation on error, got %+v", got)
			}
		})
	}
}
