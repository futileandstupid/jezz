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
	for i, s := range got.SharesCents {
		if s < 0 {
			t.Fatalf("SharesCents[%d] = %d, want >= 0", i, s)
		}
		shareSum += s
	}
	if shareSum != got.NetCents {
		t.Fatalf("sum(SharesCents) = %d, want NetCents %d", shareSum, got.NetCents)
	}
	if got.FeeCents+shareSum != grossCents {
		t.Fatalf("FeeCents (%d) + sum(SharesCents) (%d) = %d, want grossCents %d", got.FeeCents, shareSum, got.FeeCents+shareSum, grossCents)
	}
}

func TestAllocateBpsSplit_AllTiers(t *testing.T) {
	tests := []struct {
		name       string
		tier       FeeTier
		wantFee    int64
		wantNet    int64
		wantShares []int64
	}{
		{name: "retail", tier: TierRetail, wantFee: 350, wantNet: 99650, wantShares: []int64{99650}},
		{name: "plus", tier: TierPlus, wantFee: 200, wantNet: 99800, wantShares: []int64{99800}},
		{name: "prime", tier: TierPrime, wantFee: 100, wantNet: 99900, wantShares: []int64{99900}},
		{name: "sovereign", tier: TierSovereign, wantFee: 30, wantNet: 99970, wantShares: []int64{99970}},
		{name: "internal", tier: TierInternal, wantFee: 0, wantNet: 100000, wantShares: []int64{100000}},
	}

	const grossCents int64 = 100000
	weights := []int64{1}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(grossCents, tc.tier, weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got.FeeCents != tc.wantFee {
				t.Fatalf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != tc.wantNet {
				t.Fatalf("NetCents = %d, want %d", got.NetCents, tc.wantNet)
			}
			if !slices.Equal(got.SharesCents, tc.wantShares) {
				t.Fatalf("SharesCents = %v, want %v", got.SharesCents, tc.wantShares)
			}
			assertConservation(t, grossCents, weights, got)
		})
	}
}

func TestAllocateBpsSplit_SplitsAndEdgeCases(t *testing.T) {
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
			name:       "equal weights with remainder",
			grossCents: 100000,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			wantFee:    350,
			wantNet:    99650,
			wantShares: []int64{33217, 33217, 33216},
		},
		{
			name:       "unequal weights with prefix remainder",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{2, 3, 2},
			wantFee:    0,
			wantNet:    100,
			wantShares: []int64{29, 43, 28},
		},
		{
			name:       "small gross truncates fee to zero",
			grossCents: 10,
			tier:       TierRetail,
			weights:    []int64{1, 2},
			wantFee:    0,
			wantNet:    10,
			wantShares: []int64{4, 6},
		},
		{
			name:       "zero gross amount",
			grossCents: 0,
			tier:       TierPlus,
			weights:    []int64{5, 10},
			wantFee:    0,
			wantNet:    0,
			wantShares: []int64{0, 0},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			origWeights := slices.Clone(tc.weights)
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if !slices.Equal(tc.weights, origWeights) {
				t.Fatalf("weights mutated: got %v, want %v", tc.weights, origWeights)
			}
			if got.FeeCents != tc.wantFee {
				t.Fatalf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != tc.wantNet {
				t.Fatalf("NetCents = %d, want %d", got.NetCents, tc.wantNet)
			}
			if !slices.Equal(got.SharesCents, tc.wantShares) {
				t.Fatalf("SharesCents = %v, want %v", got.SharesCents, tc.wantShares)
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
		{name: "negative grossCents", grossCents: -1, tier: TierRetail, weights: []int64{1}},
		{name: "unknown tier", grossCents: 1000, tier: FeeTier("enterprise"), weights: []int64{1}},
		{name: "empty tier", grossCents: 1000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil weights", grossCents: 1000, tier: TierPrime, weights: nil},
		{name: "empty weights", grossCents: 1000, tier: TierPrime, weights: []int64{}},
		{name: "zero weight", grossCents: 1000, tier: TierSovereign, weights: []int64{2, 0, 3}},
		{name: "negative weight", grossCents: 1000, tier: TierSovereign, weights: []int64{2, -1, 3}},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("expected error, got nil (result: %+v)", got)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Fatalf("expected zero-value SplitAllocation on error, got %+v", got)
			}
		})
	}
}
