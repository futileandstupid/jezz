package bpssplit

import (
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

func TestAllocateBpsSplit_Valid(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail even split without remainder",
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
			name:       "internal equal weights with single remainder",
			grossCents: 10_000,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    10_000,
				SharesCents: []int64{3_334, 3_333, 3_333},
			},
		},
		{
			name:       "prime weighted split with remainder",
			grossCents: 1_000,
			tier:       TierPrime,
			weights:    []int64{2, 3, 2},
			want: SplitAllocation{
				FeeCents:    1,
				NetCents:    999,
				SharesCents: []int64{286, 428, 285},
			},
		},
		{
			name:       "multi-cent remainder distributed to prefix indices",
			grossCents: 101,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    101,
				SharesCents: []int64{34, 34, 33},
			},
		},
		{
			name:       "tier retail 35 bps",
			grossCents: 10_000,
			tier:       TierRetail,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    35,
				NetCents:    9_965,
				SharesCents: []int64{9_965},
			},
		},
		{
			name:       "tier plus 20 bps",
			grossCents: 10_000,
			tier:       TierPlus,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    20,
				NetCents:    9_980,
				SharesCents: []int64{9_980},
			},
		},
		{
			name:       "tier prime 10 bps",
			grossCents: 10_000,
			tier:       TierPrime,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    10,
				NetCents:    9_990,
				SharesCents: []int64{9_990},
			},
		},
		{
			name:       "tier sovereign 3 bps",
			grossCents: 10_000,
			tier:       TierSovereign,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    3,
				NetCents:    9_997,
				SharesCents: []int64{9_997},
			},
		},
		{
			name:       "tier internal 0 bps",
			grossCents: 10_000,
			tier:       TierInternal,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    10_000,
				SharesCents: []int64{10_000},
			},
		},
		{
			name:       "zero gross cents",
			grossCents: 0,
			tier:       TierPlus,
			weights:    []int64{3, 7},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    0,
				SharesCents: []int64{0, 0},
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("AllocateBpsSplit(%d, %q, %v) unexpected error: %v", tc.grossCents, tc.tier, tc.weights, err)
			}
			if !reflect.DeepEqual(got, tc.want) {
				t.Errorf("AllocateBpsSplit(%d, %q, %v) = %+v, want %+v", tc.grossCents, tc.tier, tc.weights, got, tc.want)
			}
			if got.FeeCents+got.NetCents != tc.grossCents {
				t.Errorf("conservation violated: FeeCents(%d) + NetCents(%d) != grossCents(%d)", got.FeeCents, got.NetCents, tc.grossCents)
			}
			if got.FeeCents+sumInt64(got.SharesCents) != tc.grossCents {
				t.Errorf("conservation violated: FeeCents(%d) + sum(SharesCents)(%d) != grossCents(%d)", got.FeeCents, sumInt64(got.SharesCents), tc.grossCents)
			}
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
			name:       "negative gross cents",
			grossCents: -1,
			tier:       TierRetail,
			weights:    []int64{1},
		},
		{
			name:       "unknown fee tier",
			grossCents: 10_000,
			tier:       FeeTier("enterprise"),
			weights:    []int64{1},
		},
		{
			name:       "nil weights",
			grossCents: 10_000,
			tier:       TierRetail,
			weights:    nil,
		},
		{
			name:       "empty weights",
			grossCents: 10_000,
			tier:       TierRetail,
			weights:    []int64{},
		},
		{
			name:       "zero weight",
			grossCents: 10_000,
			tier:       TierRetail,
			weights:    []int64{5, 0},
		},
		{
			name:       "negative weight",
			grossCents: 10_000,
			tier:       TierRetail,
			weights:    []int64{5, -2},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("AllocateBpsSplit(%d, %q, %v) expected error, got nil (result: %+v)", tc.grossCents, tc.tier, tc.weights, got)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Errorf("expected zero-value SplitAllocation on error, got %+v", got)
			}
		})
	}
}
