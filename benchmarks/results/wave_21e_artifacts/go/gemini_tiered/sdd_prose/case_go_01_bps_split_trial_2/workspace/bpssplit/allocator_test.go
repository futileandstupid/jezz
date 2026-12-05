package bpssplit

import (
	"reflect"
	"slices"
	"testing"
)

func assertConservation(t *testing.T, grossCents int64, weights []int64, got SplitAllocation) {
	t.Helper()

	if len(got.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(weights))
	}

	var sumShares int64
	for _, s := range got.SharesCents {
		sumShares += s
	}

	if sumShares != got.NetCents {
		t.Fatalf("sum(SharesCents) = %d, want NetCents = %d", sumShares, got.NetCents)
	}
	if got.FeeCents+sumShares != grossCents {
		t.Fatalf("FeeCents (%d) + sum(SharesCents) (%d) = %d, want grossCents = %d",
			got.FeeCents, sumShares, got.FeeCents+sumShares, grossCents)
	}
}

func TestAllocateBpsSplit_AllTiers(t *testing.T) {
	tests := []struct {
		name    string
		tier    FeeTier
		wantFee int64
		wantNet int64
	}{
		{name: "retail", tier: TierRetail, wantFee: 350, wantNet: 99650},
		{name: "plus", tier: TierPlus, wantFee: 200, wantNet: 99800},
		{name: "prime", tier: TierPrime, wantFee: 100, wantNet: 99900},
		{name: "sovereign", tier: TierSovereign, wantFee: 30, wantNet: 99970},
		{name: "internal", tier: TierInternal, wantFee: 0, wantNet: 100000},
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
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != tc.wantNet {
				t.Errorf("NetCents = %d, want %d", got.NetCents, tc.wantNet)
			}
			wantShares := []int64{tc.wantNet}
			if !slices.Equal(got.SharesCents, wantShares) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, wantShares)
			}
			assertConservation(t, grossCents, weights, got)
		})
	}
}

func TestAllocateBpsSplit_SplitsAndRemainders(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail equal weights with remainder 2",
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
			name:       "internal zero fee exact split",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{1, 3},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    100,
				SharesCents: []int64{25, 75},
			},
		},
		{
			name:       "small gross truncates fee to zero with remainder 1",
			grossCents: 50,
			tier:       TierSovereign,
			weights:    []int64{1, 2, 3},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    50,
				SharesCents: []int64{9, 16, 25},
			},
		},
		{
			name:       "zero gross cents",
			grossCents: 0,
			tier:       TierPrime,
			weights:    []int64{2, 3},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    0,
				SharesCents: []int64{0, 0},
			},
		},
		{
			name:       "single recipient gets full net",
			grossCents: 1234,
			tier:       TierPlus,
			weights:    []int64{5},
			want: SplitAllocation{
				FeeCents:    2,
				NetCents:    1232,
				SharesCents: []int64{1232},
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			weightsCopy := slices.Clone(tc.weights)
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if !reflect.DeepEqual(got, tc.want) {
				t.Errorf("got %+v, want %+v", got, tc.want)
			}
			if !slices.Equal(tc.weights, weightsCopy) {
				t.Errorf("input weights mutated: got %v, want %v", tc.weights, weightsCopy)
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
		{name: "negative gross minus one", grossCents: -1, tier: TierRetail, weights: []int64{1}},
		{name: "negative gross minus hundred", grossCents: -100, tier: TierInternal, weights: []int64{1, 2}},
		{name: "unknown tier enterprise", grossCents: 1000, tier: FeeTier("enterprise"), weights: []int64{1}},
		{name: "empty tier", grossCents: 1000, tier: FeeTier(""), weights: []int64{1}},
		{name: "nil weights", grossCents: 1000, tier: TierPlus, weights: nil},
		{name: "empty weights", grossCents: 1000, tier: TierPlus, weights: []int64{}},
		{name: "zero weight", grossCents: 1000, tier: TierPlus, weights: []int64{2, 0, 3}},
		{name: "negative weight", grossCents: 1000, tier: TierPlus, weights: []int64{2, -1}},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("expected error, got nil (result: %+v)", got)
			}
			if !reflect.DeepEqual(got, SplitAllocation{}) {
				t.Errorf("expected zero-value SplitAllocation on error, got %+v", got)
			}
		})
	}
}
