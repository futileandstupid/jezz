package bpssplit

import (
	"errors"
	"reflect"
	"testing"
)

func sumInt64(vals []int64) int64 {
	var total int64
	for _, v := range vals {
		total += v
	}
	return total
}

func TestAllocateBpsSplit_AcceptanceAndTiers(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail tier with prefix remainder distribution",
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
			name:       "plus tier non-zero gross",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{2, 3},
			want: SplitAllocation{
				FeeCents:    20,
				NetCents:    9980,
				SharesCents: []int64{3992, 5988},
			},
		},
		{
			name:       "prime tier uneven weights zero remainder",
			grossCents: 100000,
			tier:       TierPrime,
			weights:    []int64{1, 3},
			want: SplitAllocation{
				FeeCents:    100,
				NetCents:    99900,
				SharesCents: []int64{24975, 74925},
			},
		},
		{
			name:       "sovereign low-fee tier",
			grossCents: 10000,
			tier:       TierSovereign,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    3,
				NetCents:    9997,
				SharesCents: []int64{9997},
			},
		},
		{
			name:       "internal zero-fee tier",
			grossCents: 50000,
			tier:       TierInternal,
			weights:    []int64{2, 3, 5},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    50000,
				SharesCents: []int64{10000, 15000, 25000},
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("got %+v, want %+v", got, tc.want)
			}
			if got.FeeCents+sumInt64(got.SharesCents) != tc.grossCents {
				t.Fatalf("conservation failed: fee=%d shares=%v gross=%d", got.FeeCents, got.SharesCents, tc.grossCents)
			}
		})
	}
}

func TestAllocateBpsSplit_BoundariesAndImmutability(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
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
			name:       "small gross with integer floor fee truncation",
			grossCents: 250,
			tier:       TierRetail,
			weights:    []int64{1, 2},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    250,
				SharesCents: []int64{84, 166},
			},
		},
		{
			name:       "single cent gross across multiple recipients",
			grossCents: 1,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    1,
				SharesCents: []int64{1, 0, 0},
			},
		},
		{
			name:       "maximum remainder len(weights)-1",
			grossCents: 99,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    99,
				SharesCents: []int64{25, 25, 25, 24},
			},
		},
		{
			name:       "large int64 amount without floating point loss",
			grossCents: 1_000_000_000_000,
			tier:       TierPrime,
			weights:    []int64{3, 7},
			want: SplitAllocation{
				FeeCents:    1_000_000_000,
				NetCents:    999_000_000_000,
				SharesCents: []int64{299_700_000_000, 699_300_000_000},
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			weightsCopy := append([]int64(nil), tc.weights...)
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("got %+v, want %+v", got, tc.want)
			}
			if !reflect.DeepEqual(tc.weights, weightsCopy) {
				t.Fatalf("input weights mutated: got %v, want %v", tc.weights, weightsCopy)
			}
		})
	}
}

func TestAllocateBpsSplit_ConservationSweep(t *testing.T) {
	tiers := []FeeTier{TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal}
	grossAmounts := []int64{0, 1, 7, 250, 9999, 10000, 123456789}
	weightVectors := [][]int64{
		{1},
		{1, 1},
		{1, 1, 1},
		{1, 2, 3, 4},
		{7, 13, 29},
	}

	for _, tier := range tiers {
		for _, gross := range grossAmounts {
			for _, weights := range weightVectors {
				got, err := AllocateBpsSplit(gross, tier, weights)
				if err != nil {
					t.Fatalf("tier=%q gross=%d weights=%v unexpected error: %v", tier, gross, weights, err)
				}
				if len(got.SharesCents) != len(weights) {
					t.Fatalf("len(SharesCents)=%d, want %d", len(got.SharesCents), len(weights))
				}
				sharesSum := sumInt64(got.SharesCents)
				if sharesSum != got.NetCents {
					t.Fatalf("tier=%q gross=%d weights=%v: sum(SharesCents)=%d != NetCents=%d", tier, gross, weights, sharesSum, got.NetCents)
				}
				if got.FeeCents+sharesSum != gross {
					t.Fatalf("tier=%q gross=%d weights=%v: FeeCents(%d)+sum(SharesCents)(%d) != gross(%d)", tier, gross, weights, got.FeeCents, sharesSum, gross)
				}
			}
		}
	}
}

func TestAllocateBpsSplit_Errors(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		wantErr    error
	}{
		{
			name:       "negative gross -1",
			grossCents: -1,
			tier:       TierRetail,
			weights:    []int64{1},
			wantErr:    ErrNegativeGrossCents,
		},
		{
			name:       "negative gross -10000",
			grossCents: -10000,
			tier:       TierPlus,
			weights:    []int64{1, 2},
			wantErr:    ErrNegativeGrossCents,
		},
		{
			name:       "unknown tier enterprise",
			grossCents: 10000,
			tier:       FeeTier("enterprise"),
			weights:    []int64{1},
			wantErr:    ErrUnknownFeeTier,
		},
		{
			name:       "empty tier",
			grossCents: 10000,
			tier:       FeeTier(""),
			weights:    []int64{1},
			wantErr:    ErrUnknownFeeTier,
		},
		{
			name:       "case mismatched tier",
			grossCents: 10000,
			tier:       FeeTier("RETAIL"),
			weights:    []int64{1},
			wantErr:    ErrUnknownFeeTier,
		},
		{
			name:       "nil weights",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    nil,
			wantErr:    ErrEmptyWeights,
		},
		{
			name:       "empty weights",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{},
			wantErr:    ErrEmptyWeights,
		},
		{
			name:       "zero weight element",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{5, 0},
			wantErr:    ErrNonPositiveWeight,
		},
		{
			name:       "negative weight element",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{5, -2},
			wantErr:    ErrNonPositiveWeight,
		},
		{
			name:       "single zero weight",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{0},
			wantErr:    ErrNonPositiveWeight,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("expected error, got nil")
			}
			if !errors.Is(err, tc.wantErr) {
				t.Fatalf("got error %v, want errors.Is(_, %v)", err, tc.wantErr)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Fatalf("expected zero SplitAllocation, got %+v", got)
			}
		})
	}
}
