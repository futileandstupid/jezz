package bpssplit

import (
	"slices"
	"testing"
)

func assertConservation(t *testing.T, grossCents int64, weights []int64, got SplitAllocation) {
	t.Helper()
	if got.FeeCents < 0 {
		t.Fatalf("FeeCents = %d, want >= 0", got.FeeCents)
	}
	if got.NetCents < 0 {
		t.Fatalf("NetCents = %d, want >= 0", got.NetCents)
	}
	if len(got.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
	}
	var sumShares int64
	for i, share := range got.SharesCents {
		if share < 0 {
			t.Fatalf("SharesCents[%d] = %d, want >= 0", i, share)
		}
		sumShares += share
	}
	if sumShares != got.NetCents {
		t.Fatalf("sum(SharesCents) = %d, want NetCents = %d", sumShares, got.NetCents)
	}
	if got.FeeCents+sumShares != grossCents {
		t.Fatalf("FeeCents + sum(SharesCents) = %d, want grossCents = %d", got.FeeCents+sumShares, grossCents)
	}
}

func TestAllocateBpsSplit_Valid(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail exact division",
			grossCents: 100_000,
			tier:       TierRetail,
			weights:    []int64{1, 1},
			want: SplitAllocation{
				FeeCents:    350,
				NetCents:    99_650,
				SharesCents: []int64{49_825, 49_825},
			},
		},
		{
			name:       "internal zero bps with remainder to first index",
			grossCents: 10_000,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    10_000,
				SharesCents: []int64{3334, 3333, 3333},
			},
		},
		{
			name:       "sovereign small gross truncating fee to zero with unequal weights",
			grossCents: 1_000,
			tier:       TierSovereign,
			weights:    []int64{2, 3, 4},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    1_000,
				SharesCents: []int64{223, 333, 444},
			},
		},
		{
			name:       "sovereign non-zero fee",
			grossCents: 100_000,
			tier:       TierSovereign,
			weights:    []int64{1, 3},
			want: SplitAllocation{
				FeeCents:    30,
				NetCents:    99_970,
				SharesCents: []int64{24_993, 74_977},
			},
		},
		{
			name:       "plus tier 20 bps",
			grossCents: 50_000,
			tier:       TierPlus,
			weights:    []int64{3, 7},
			want: SplitAllocation{
				FeeCents:    100,
				NetCents:    49_900,
				SharesCents: []int64{14_970, 34_930},
			},
		},
		{
			name:       "prime tier 10 bps",
			grossCents: 50_000,
			tier:       TierPrime,
			weights:    []int64{3, 7},
			want: SplitAllocation{
				FeeCents:    50,
				NetCents:    49_950,
				SharesCents: []int64{14_985, 34_965},
			},
		},
		{
			name:       "multi-cent remainder distributed to prefix indices",
			grossCents: 10,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    10,
				SharesCents: []int64{3, 3, 2, 2},
			},
		},
		{
			name:       "zero gross cents",
			grossCents: 0,
			tier:       TierRetail,
			weights:    []int64{1, 2},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    0,
				SharesCents: []int64{0, 0},
			},
		},
		{
			name:       "single weight",
			grossCents: 1_234,
			tier:       TierPlus,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    2,
				NetCents:    1_232,
				SharesCents: []int64{1_232},
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
			}
			assertConservation(t, tc.grossCents, tc.weights, got)
			if got.FeeCents != tc.want.FeeCents {
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.want.FeeCents)
			}
			if got.NetCents != tc.want.NetCents {
				t.Errorf("NetCents = %d, want %d", got.NetCents, tc.want.NetCents)
			}
			if !slices.Equal(got.SharesCents, tc.want.SharesCents) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, tc.want.SharesCents)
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
			name:       "negative gross cents",
			grossCents: -1,
			tier:       TierRetail,
			weights:    []int64{1},
		},
		{
			name:       "unknown fee tier",
			grossCents: 1_000,
			tier:       FeeTier("enterprise"),
			weights:    []int64{1},
		},
		{
			name:       "nil weights",
			grossCents: 1_000,
			tier:       TierPrime,
			weights:    nil,
		},
		{
			name:       "empty weights",
			grossCents: 1_000,
			tier:       TierPrime,
			weights:    []int64{},
		},
		{
			name:       "zero weight element",
			grossCents: 1_000,
			tier:       TierPlus,
			weights:    []int64{2, 0},
		},
		{
			name:       "negative weight element",
			grossCents: 1_000,
			tier:       TierPlus,
			weights:    []int64{2, -1},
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
