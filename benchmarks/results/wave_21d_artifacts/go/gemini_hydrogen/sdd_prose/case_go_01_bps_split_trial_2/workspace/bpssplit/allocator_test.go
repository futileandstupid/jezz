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

func TestAllocateBpsSplit_FeeTiers(t *testing.T) {
	tests := []struct {
		name       string
		tier       FeeTier
		grossCents int64
		wantFee    int64
		wantNet    int64
	}{
		{
			name:       "retail 35 bps",
			tier:       TierRetail,
			grossCents: 10000,
			wantFee:    35,
			wantNet:    9965,
		},
		{
			name:       "plus 20 bps",
			tier:       TierPlus,
			grossCents: 10000,
			wantFee:    20,
			wantNet:    9980,
		},
		{
			name:       "prime 10 bps",
			tier:       TierPrime,
			grossCents: 10000,
			wantFee:    10,
			wantNet:    9990,
		},
		{
			name:       "sovereign 3 bps",
			tier:       TierSovereign,
			grossCents: 10000,
			wantFee:    3,
			wantNet:    9997,
		},
		{
			name:       "internal 0 bps",
			tier:       TierInternal,
			grossCents: 10000,
			wantFee:    0,
			wantNet:    10000,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, []int64{1})
			if err != nil {
				t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
			}
			if got.FeeCents != tc.wantFee {
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != tc.wantNet {
				t.Errorf("NetCents = %d, want %d", got.NetCents, tc.wantNet)
			}
			wantShares := []int64{tc.wantNet}
			if !reflect.DeepEqual(got.SharesCents, wantShares) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, wantShares)
			}
			if got.FeeCents+sumInt64(got.SharesCents) != tc.grossCents {
				t.Errorf("conservation failed: %d + %d != %d", got.FeeCents, sumInt64(got.SharesCents), tc.grossCents)
			}
		})
	}
}

func TestAllocateBpsSplit_ProRataAndRemainders(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail even split with 1 cent remainder",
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
			name:       "internal three-way equal split",
			grossCents: 1000,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    1000,
				SharesCents: []int64{334, 333, 333},
			},
		},
		{
			name:       "weighted recipients 1:2:4",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{1, 2, 4},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    100,
				SharesCents: []int64{15, 28, 57},
			},
		},
		{
			name:       "multi-cent remainder rem=2 across 4 equal weights",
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
			name:       "multi-cent remainder rem=3 across weighted recipients",
			grossCents: 107,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 7},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    107,
				SharesCents: []int64{11, 11, 11, 74},
			},
		},
		{
			name:       "zero gross amount",
			grossCents: 0,
			tier:       TierPlus,
			weights:    []int64{3, 5},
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
				t.Fatalf("AllocateBpsSplit() unexpected error: %v", err)
			}
			if !reflect.DeepEqual(got, tc.want) {
				t.Errorf("AllocateBpsSplit() = %+v, want %+v", got, tc.want)
			}
			if len(got.SharesCents) != len(tc.weights) {
				t.Errorf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(tc.weights))
			}
			sharesSum := sumInt64(got.SharesCents)
			if sharesSum != got.NetCents {
				t.Errorf("sum(SharesCents) = %d, want NetCents %d", sharesSum, got.NetCents)
			}
			if got.FeeCents+sharesSum != tc.grossCents {
				t.Errorf("conservation failed: %d + %d != %d", got.FeeCents, sharesSum, tc.grossCents)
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
			name:       "negative grossCents",
			grossCents: -1,
			tier:       TierRetail,
			weights:    []int64{1},
		},
		{
			name:       "unknown fee tier",
			grossCents: 1000,
			tier:       FeeTier("vip"),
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
			name:       "zero weight",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    []int64{2, 0},
		},
		{
			name:       "negative weight",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    []int64{2, -3},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("AllocateBpsSplit() expected error, got nil (result: %+v)", got)
			}
			if !reflect.DeepEqual(got, SplitAllocation{}) {
				t.Errorf("expected zero-value SplitAllocation on error, got %+v", got)
			}
		})
	}
}
