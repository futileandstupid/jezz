package bpssplit

import (
	"reflect"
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

func TestAllocateBpsSplit_TiersAndTruncation(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		want       SplitAllocation
	}{
		{
			name:       "retail 35 bps uneven split",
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
			name:       "internal 0 bps split",
			grossCents: 1000,
			tier:       TierInternal,
			weights:    []int64{3, 7},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    1000,
				SharesCents: []int64{300, 700},
			},
		},
		{
			name:       "plus 20 bps single recipient",
			grossCents: 50000,
			tier:       TierPlus,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    100,
				NetCents:    49900,
				SharesCents: []int64{49900},
			},
		},
		{
			name:       "prime 10 bps single recipient",
			grossCents: 50000,
			tier:       TierPrime,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    50,
				NetCents:    49950,
				SharesCents: []int64{49950},
			},
		},
		{
			name:       "sovereign 3 bps single recipient",
			grossCents: 50000,
			tier:       TierSovereign,
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    15,
				NetCents:    49985,
				SharesCents: []int64{49985},
			},
		},
		{
			name:       "integer fee truncation",
			grossCents: 285,
			tier:       TierRetail, // 285 * 35 = 9975 -> 9975 / 10000 = 0
			weights:    []int64{1},
			want: SplitAllocation{
				FeeCents:    0,
				NetCents:    285,
				SharesCents: []int64{285},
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
				t.Fatalf("got %+v, want %+v", got, tc.want)
			}
		})
	}
}

func TestAllocateBpsSplit_RemainderDistribution(t *testing.T) {
	tests := []struct {
		name       string
		grossCents int64
		tier       FeeTier
		weights    []int64
		wantShares []int64
	}{
		{
			name:       "rem = 0 with unequal weights",
			grossCents: 100,
			tier:       TierInternal,
			weights:    []int64{1, 3, 6},
			wantShares: []int64{10, 30, 60},
		},
		{
			name:       "rem = 2 with unequal weights",
			grossCents: 10,
			tier:       TierInternal,
			weights:    []int64{1, 2, 4}, // total=7: bases [1, 2, 5], sum=8, rem=2
			wantShares: []int64{2, 3, 5},
		},
		{
			name:       "rem = 1 exact case",
			grossCents: 10,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1}, // bases [3, 3, 3], rem=1
			wantShares: []int64{4, 3, 3},
		},
		{
			name:       "rem = len(weights)-1",
			grossCents: 11,
			tier:       TierInternal,
			weights:    []int64{1, 2, 1}, // total=4: bases [2, 5, 2], sum=9, rem=2
			wantShares: []int64{3, 6, 2},
		},
		{
			name:       "rem = 3 of 4 recipients",
			grossCents: 7,
			tier:       TierInternal,
			weights:    []int64{1, 1, 1, 1}, // bases [1, 1, 1, 1], rem=3
			wantShares: []int64{2, 2, 2, 1},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if !slices.Equal(got.SharesCents, tc.wantShares) {
				t.Fatalf("SharesCents = %v, want %v", got.SharesCents, tc.wantShares)
			}
		})
	}
}

func TestAllocateBpsSplit_BoundariesAndImmutability(t *testing.T) {
	t.Run("zero gross cents", func(t *testing.T) {
		got, err := AllocateBpsSplit(0, TierRetail, []int64{2, 5})
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		want := SplitAllocation{
			FeeCents:    0,
			NetCents:    0,
			SharesCents: []int64{0, 0},
		}
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("got %+v, want %+v", got, want)
		}
	})

	t.Run("single recipient non-unit weight", func(t *testing.T) {
		got, err := AllocateBpsSplit(10000, TierPrime, []int64{42})
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		want := SplitAllocation{
			FeeCents:    10,
			NetCents:    9990,
			SharesCents: []int64{9990},
		}
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("got %+v, want %+v", got, want)
		}
	})

	t.Run("small gross where netCents < len(weights)", func(t *testing.T) {
		got, err := AllocateBpsSplit(2, TierRetail, []int64{1, 1, 1, 1})
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		want := SplitAllocation{
			FeeCents:    0,
			NetCents:    2,
			SharesCents: []int64{1, 1, 0, 0},
		}
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("got %+v, want %+v", got, want)
		}
	})

	t.Run("weights slice is not mutated", func(t *testing.T) {
		weights := []int64{3, 5, 7}
		orig := slices.Clone(weights)
		_, err := AllocateBpsSplit(12345, TierPlus, weights)
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		if !slices.Equal(weights, orig) {
			t.Fatalf("weights mutated: got %v, want %v", weights, orig)
		}
	})
}

func TestAllocateBpsSplit_ConservationSweep(t *testing.T) {
	grossAmounts := []int64{0, 1, 2, 7, 99, 100, 999, 10000, 123456, 1000000}
	tiers := []FeeTier{TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal}
	weightSets := [][]int64{
		{1},
		{1, 1},
		{1, 1, 1},
		{1, 2, 3, 4},
		{17, 29, 53, 101},
		{1000, 1, 1, 1, 1},
	}

	for _, gross := range grossAmounts {
		for _, tier := range tiers {
			for _, weights := range weightSets {
				got, err := AllocateBpsSplit(gross, tier, weights)
				if err != nil {
					t.Fatalf("gross=%d tier=%q weights=%v unexpected error: %v", gross, tier, weights, err)
				}
				if len(got.SharesCents) != len(weights) {
					t.Fatalf("gross=%d tier=%q weights=%v len(SharesCents)=%d, want %d", gross, tier, weights, len(got.SharesCents), len(weights))
				}
				shareSum := sumInt64(got.SharesCents)
				if shareSum != got.NetCents {
					t.Fatalf("gross=%d tier=%q weights=%v sum(SharesCents)=%d != NetCents=%d", gross, tier, weights, shareSum, got.NetCents)
				}
				if got.FeeCents+shareSum != gross {
					t.Fatalf("gross=%d tier=%q weights=%v FeeCents(%d)+sum(SharesCents)(%d) != gross(%d)", gross, tier, weights, got.FeeCents, shareSum, gross)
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
	}{
		{
			name:       "negative gross -1",
			grossCents: -1,
			tier:       TierRetail,
			weights:    []int64{1},
		},
		{
			name:       "negative gross -10000",
			grossCents: -10000,
			tier:       TierInternal,
			weights:    []int64{1, 2},
		},
		{
			name:       "unknown tier enterprise",
			grossCents: 1000,
			tier:       FeeTier("enterprise"),
			weights:    []int64{1, 2},
		},
		{
			name:       "empty tier",
			grossCents: 1000,
			tier:       FeeTier(""),
			weights:    []int64{1},
		},
		{
			name:       "wrong case tier",
			grossCents: 1000,
			tier:       FeeTier("RETAIL"),
			weights:    []int64{1},
		},
		{
			name:       "nil weights",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    nil,
		},
		{
			name:       "empty weights",
			grossCents: 1000,
			tier:       TierPlus,
			weights:    []int64{},
		},
		{
			name:       "zero weight",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    []int64{5, 0},
		},
		{
			name:       "negative weight",
			grossCents: 1000,
			tier:       TierPrime,
			weights:    []int64{5, -2},
		},
		{
			name:       "single negative weight",
			grossCents: 1000,
			tier:       TierSovereign,
			weights:    []int64{-1},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.grossCents, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("expected error, got nil (result=%+v)", got)
			}
			if !reflect.DeepEqual(got, SplitAllocation{}) {
				t.Fatalf("expected zero SplitAllocation on error, got %+v", got)
			}
		})
	}
}
