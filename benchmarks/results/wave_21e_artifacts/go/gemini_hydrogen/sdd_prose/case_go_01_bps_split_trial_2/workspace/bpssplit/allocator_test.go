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

func TestAllocateBpsSplit_ValidCases(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail fee and equal split with remainder",
			grossCents: 10_000,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    35,
				NetCents:    9965,
				SharesCents: []int64{3322, 3322, 3321},
			},
		},
		{
			name:       "internal tier zero fee and weighted split",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{2, 3},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    100,
				SharesCents: []int64{40, 60},
			},
		},
		{
			name:       "plus tier 20 bps",
			grossCents: 10_000,
			tier:       TierPlus,
			weights:    []int64{1, 3},
			want: SplitAllocation{
				FeeCents:    20,
				NetCents:    9980,
				SharesCents: []int64{2495, 7485},
			},
		},
		{
			name:       "prime tier 10 bps with remainder",
			grossCents: 10_000,
			tier:       TierPrime,
			weights:    []int64{1, 2, 4},
			want: SplitAllocation{
				FeeCents:    10,
				NetCents:    9990,
				SharesCents: []int64{1428, 2854, 5708},
			},
		},
		{
			name:       "sovereign tier 3 bps",
			grossCents: 10_000,
			tier:       TierSovereign,
			weights:    []int64{1, 1},
			want: SplitAllocation{
				FeeCents:    3,
				NetCents:    9997,
				SharesCents: []int64{4999, 4998},
			},
		},
		{
			name:       "zero gross cents with valid tier and weights",
			grossCents: 0,
			tier:       TierPrime,
			weights:    []int64{1, 2},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    0,
				SharesCents: []int64{0, 0},
			},
		},
		{
			name:       "small gross with truncating fee",
			grossCents: 7,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    7,
				SharesCents: []int64{2, 2, 2, 1},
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
			shareSum := sumInt64(got.SharesCents)
			if shareSum != got.NetCents {
				t.Fatalf("sum(SharesCents)=%d != NetCents=%d", shareSum, got.NetCents)
			}
			if got.FeeCents+shareSum != tc.grossCents {
				t.Fatalf("FeeCents+sum(SharesCents)=%d != grossCents=%d", got.FeeCents+shareSum, tc.grossCents)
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
			name:       "negative gross minus one",
			grossCents: -1,
			tier:       TierPlus,
			weights:    []int64{1},
		},
		{
			name:       "negative gross large",
			grossCents: -1000,
			tier:       TierRetail,
			weights:    []int64{1, 2},
		},
		{
			name:       "unknown fee tier",
			grossCents: 1000,
			tier:       FeeTier("enterprise"),
			weights:    []int64{1, 2},
		},
		{
			name:       "empty fee tier",
			grossCents: 1000,
			tier:       FeeTier(""),
			weights:    []int64{1},
		},
		{
			name:       "empty weights slice",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    []int64{},
		},
		{
			name:       "nil weights slice",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    nil,
		},
		{
			name:       "zero weight element",
			grossCents: 1000,
			tier:       TierRetail,
			weights:    []int64{2, 0, 1},
		},
		{
			name:       "negative weight element",
			grossCents: 1000,
			tier:       TierRetail,
			weights:    []int64{2, -1},
		},
		{
			name:       "single zero weight",
			grossCents: 1000,
			tier:       TierRetail,
			weights:    []int64{0},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("expected error, got nil (allocation=%+v)", got)
			}
			if !reflect.DeepEqual(got, SplitAllocation{}) {
				t.Fatalf("expected zero SplitAllocation on error, got %+v", got)
			}
		})
	}
}
