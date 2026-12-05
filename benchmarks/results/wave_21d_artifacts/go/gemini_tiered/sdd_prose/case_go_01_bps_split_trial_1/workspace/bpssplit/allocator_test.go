package bpssplit

import (
	"slices"
	"testing"
)

func assertConservation(t *testing.T, grossCents int64, weights []int64, got SplitAllocation) {
	t.Helper()

	if len(got.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
	}

	var shareSum int64
	for _, s := range got.SharesCents {
		shareSum += s
	}

	if shareSum != got.NetCents {
		t.Fatalf("sum(SharesCents) = %d, want NetCents %d", shareSum, got.NetCents)
	}

	if got.FeeCents+shareSum != grossCents {
		t.Fatalf("FeeCents (%d) + sum(SharesCents) (%d) = %d, want grossCents %d",
			got.FeeCents, shareSum, got.FeeCents+shareSum, grossCents)
	}
}

func TestAllocateBpsSplit_AcceptanceAndEdgeCases(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail tier with remainder distribution",
			grossCents: 10000,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    35,
				NetCents:    9965,
				SharesCents: []int64{3322, 3322, 3321},
			},
		},
		{
			name:       "internal tier zero fee unequal weights",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{1, 2, 3},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    100,
				SharesCents: []int64{17, 33, 50},
			},
		},
		{
			name:       "tier retail single recipient",
			grossCents: 100000,
			tier:       TierRetail,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    350,
				NetCents:    99650,
				SharesCents: []int64{99650},
			},
		},
		{
			name:       "tier plus single recipient",
			grossCents: 100000,
			tier:       TierPlus,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    200,
				NetCents:    99800,
				SharesCents: []int64{99800},
			},
		},
		{
			name:       "tier prime single recipient",
			grossCents: 100000,
			tier:       TierPrime,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    100,
				NetCents:    99900,
				SharesCents: []int64{99900},
			},
		},
		{
			name:       "tier sovereign single recipient",
			grossCents: 100000,
			tier:       TierSovereign,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    30,
				NetCents:    99970,
				SharesCents: []int64{99970},
			},
		},
		{
			name:       "tier internal single recipient",
			grossCents: 100000,
			tier:       TierInternal,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    100000,
				SharesCents: []int64{100000},
			},
		},
		{
			name:       "zero gross amount",
			grossCents: 0,
			tier:       TierPlus,
			weights:    []int64{2, 3},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    0,
				SharesCents: []int64{0, 0},
			},
		},
		{
			name:       "small gross fee truncates to zero",
			grossCents: 10,
			tier:       TierRetail,
			weights:    []int64{1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    10,
				SharesCents: []int64{5, 5},
			},
		},
		{
			name:       "exact division zero remainder",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    []int64{1, 2, 6},
			want: SplitAllocation{
				FeeCents:    1,
				NetCents:    999,
				SharesCents: []int64{111, 222, 666},
			},
		},
		{
			name:       "maximum remainder len(weights)-1",
			grossCents: 11,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    11,
				SharesCents: []int64{3, 3, 3, 2},
			},
		},
		{
			name:       "netCents smaller than len(weights)",
			grossCents: 2,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    2,
				SharesCents: []int64{1, 1, 0, 0, 0},
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
			}
			if got.FeeCents != tc.want.FeeCents {
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.want.FeeCents)
			}
			if got.NetCents != tc.want.NetCents {
				t.Errorf("NetCents = %d, want %d", got.NetCents, tc.want.NetCents)
			}
			if !slices.Equal(got.SharesCents, tc.want.SharesCents) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, tc.want.SharesCents)
			}
			assertConservation(t, tc.grossCents, tc.weights, got)
		})
	}
}

func TestAllocateBpsSplit_Errors(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{
			name:       "negative grossCents -1",
			grossCents: -1,
			tier:       TierPrime,
			weights:    []int64{1},
		},
		{
			name:       "negative grossCents -10000",
			grossCents: -10000,
			tier:       TierRetail,
			weights:    []int64{1, 2},
		},
		{
			name:       "unknown tier enterprise",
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
			name:       "case sensitive unknown tier RETAIL",
			grossCents: 1000,
			tier:       FeeTier("RETAIL"),
			weights:    []int64{1},
		},
		{
			name:       "nil weights",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    nil,
		},
		{
			name:       "empty weights",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    []int64{},
		},
		{
			name:       "zero weight element",
			grossCents: 1000,
			tier:       TierRetail,
			weights:    []int64{5, 0},
		},
		{
			name:       "single zero weight",
			grossCents: 1000,
			tier:       TierRetail,
			weights:    []int64{0},
		},
		{
			name:       "negative weight element",
			grossCents: 1000,
			tier:       TierRetail,
			weights:    []int64{5, -2},
		},
		{
			name:       "single negative weight",
			grossCents: 1000,
			tier:       TierRetail,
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

func TestAllocateBpsSplit_WeightsImmutable(t *testing.T) {
	weights := []int64{3, 5, 7}
	wantWeights := slices.Clone(weights)

	got, err := AllocateBpsSplit(10000, TierRetail, weights)
	if err != nil {
		t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
	}
	assertConservation(t, 10000, weights, got)

	if !slices.Equal(weights, wantWeights) {
		t.Fatalf("weights mutated: got %v, want %v", weights, wantWeights)
	}
}
