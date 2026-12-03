package bpssplit

import (
	"reflect"
	"testing"
)

func TestAllocateBpsSplitValid(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail tier even split",
			grossCents: 10000,
			tier:       TierRetail,
			weights:    []int64{1, 1},
			want: SplitAllocation{
				FeeCents:    35,
				NetCents:    9965,
				SharesCents: []int64{4983, 4982},
			},
		},
		{
			name:       "internal tier remainder prefix distribution",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    100,
				SharesCents: []int64{34, 33, 33},
			},
		},
		{
			name:       "sovereign tier zero gross",
			grossCents: 0,
			tier:       TierSovereign,
			weights:    []int64{2, 3},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    0,
				SharesCents: []int64{0, 0},
			},
		},
		{
			name:       "plus tier 20 bps",
			grossCents: 10000,
			tier:       TierPlus,
			weights:    []int64{1, 3},
			want: SplitAllocation{
				FeeCents:    20,
				NetCents:    9980,
				SharesCents: []int64{2495, 7485},
			},
		},
		{
			name:       "prime tier 10 bps",
			grossCents: 10000,
			tier:       TierPrime,
			weights:    []int64{2, 3},
			want: SplitAllocation{
				FeeCents:    10,
				NetCents:    9990,
				SharesCents: []int64{3996, 5994},
			},
		},
		{
			name:       "sovereign tier 3 bps",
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
			name:       "unequal weights with remainder prefix",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{2, 3, 4},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    100,
				SharesCents: []int64{23, 33, 44},
			},
		},
		{
			name:       "single weight receives full net",
			grossCents: 5000,
			tier:       TierPlus,
			weights:    []int64{7},
			want: SplitAllocation{
				FeeCents:    10,
				NetCents:    4990,
				SharesCents: []int64{4990},
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
			}
			if !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("AllocateBpsSplit() = %+v, want %+v", got, tc.want)
			}

			if len(got.SharesCents) != len(tc.weights) {
				t.Fatalf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(tc.weights))
			}

			var shareSum int64
			for _, s := range got.SharesCents {
				shareSum += s
			}
			if shareSum != got.NetCents {
				t.Fatalf("sum(SharesCents) = %d, want NetCents = %d", shareSum, got.NetCents)
			}
			if got.FeeCents+shareSum != tc.grossCents {
				t.Fatalf("FeeCents + sum(SharesCents) = %d, want grossCents = %d", got.FeeCents+shareSum, tc.grossCents)
			}
		})
	}
}

func TestAllocateBpsSplitErrors(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
	}{
		{
			name:       "negative gross cents",
			grossCents: -1,
			tier:       TierPlus,
			weights:    []int64{1},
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
			name:       "empty weights slice",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    []int64{},
		},
		{
			name:       "nil weights slice",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    nil,
		},
		{
			name:       "zero weight element",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    []int64{3, 0, 2},
		},
		{
			name:       "negative weight element",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    []int64{3, -1, 2},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("AllocateBpsSplit() expected error, got nil (result: %+v)", got)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Fatalf("AllocateBpsSplit() expected zero SplitAllocation on error, got %+v", got)
			}
		})
	}
}
