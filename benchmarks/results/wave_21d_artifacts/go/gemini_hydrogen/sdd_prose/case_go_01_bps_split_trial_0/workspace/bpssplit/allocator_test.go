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

func TestAllocateBpsSplit_Valid(t *testing.T) {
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
			name:       "retail tier equal split with remainder",
			grossCents: 10000,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			wantFee:    35,
			wantNet:    9965,
			wantShares: []int64{3322, 3322, 3321},
		},
		{
			name:       "plus tier exact asymmetric split",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{1, 3},
			wantFee:    20,
			wantNet:    9980,
			wantShares: []int64{2495, 7485},
		},
		{
			name:       "prime tier single recipient",
			grossCents: 100000,
			tier:       TierPrime,
			weights:    []int64{1},
			wantFee:    100,
			wantNet:    99900,
			wantShares: []int64{99900},
		},
		{
			name:       "sovereign tier single recipient",
			grossCents: 100000,
			tier:       TierSovereign,
			weights:    []int64{1},
			wantFee:    30,
			wantNet:    99970,
			wantShares: []int64{99970},
		},
		{
			name:       "internal tier zero fee",
			grossCents: 100000,
			tier:       TierInternal,
			weights:    []int64{1},
			wantFee:    0,
			wantNet:    100000,
			wantShares: []int64{100000},
		},
		{
			name:       "zero gross amount",
			grossCents: 0,
			tier:       TierRetail,
			weights:    []int64{2, 3},
			wantFee:    0,
			wantNet:    0,
			wantShares: []int64{0, 0},
		},
		{
			name:       "asymmetric weights with remainder",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{2, 3, 4},
			wantFee:    0,
			wantNet:    100,
			wantShares: []int64{23, 34, 43},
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

			// Conservation invariants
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

func TestAllocateBpsSplit_Invalid(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{
			name:       "negative grossCents",
			grossCents: -1,
			tier:       TierRetail,
			weights:    []int64{1},
		},
		{
			name:       "unknown fee tier",
			grossCents: 1000,
			tier:       FeeTier("enterprise"),
			weights:    []int64{1},
		},
		{
			name:       "nil weights",
			grossCents: 1000,
			tier:       TierInternal,
			weights:    nil,
		},
		{
			name:       "empty weights",
			grossCents: 1000,
			tier:       TierInternal,
			weights:    []int64{},
		},
		{
			name:       "zero weight",
			grossCents: 1000,
			tier:       TierInternal,
			weights:    []int64{2, 0},
		},
		{
			name:       "negative weight",
			grossCents: 1000,
			tier:       TierInternal,
			weights:    []int64{2, -1},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("AllocateBpsSplit() expected error, got nil (result=%+v)", got)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Errorf("expected zero-value SplitAllocation on error, got %+v", got)
			}
		})
	}
}
