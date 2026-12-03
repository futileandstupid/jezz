package bpssplit

import (
	"errors"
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

func TestAllocateBpsSplit_AllTiers(t *testing.T) {
	tests := []struct {
		name       string
		tier       FeeTier
		wantFee    int64
		wantNet    int64
		wantShares []int64
	}{
		{
			name:       "retail 35 bps",
			tier:       TierRetail,
			wantFee:    350,
			wantNet:    99650,
			wantShares: []int64{99650},
		},
		{
			name:       "plus 20 bps",
			tier:       TierPlus,
			wantFee:    200,
			wantNet:    99800,
			wantShares: []int64{99800},
		},
		{
			name:       "prime 10 bps",
			tier:       TierPrime,
			wantFee:    100,
			wantNet:    99900,
			wantShares: []int64{99900},
		},
		{
			name:       "sovereign 3 bps",
			tier:       TierSovereign,
			wantFee:    30,
			wantNet:    99970,
			wantShares: []int64{99970},
		},
		{
			name:       "internal 0 bps",
			tier:       TierInternal,
			wantFee:    0,
			wantNet:    100000,
			wantShares: []int64{100000},
		},
	}

	const gross int64 = 100000
	weights := []int64{1}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(gross, tc.tier, weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got.FeeCents != tc.wantFee {
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != tc.wantNet {
				t.Errorf("NetCents = %d, want %d", got.NetCents, tc.wantNet)
			}
			if !slices.Equal(got.SharesCents, tc.wantShares) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, tc.wantShares)
			}
			if got.FeeCents+sumInt64(got.SharesCents) != gross {
				t.Errorf("cent conservation failed: fee(%d) + shares(%d) != gross(%d)", got.FeeCents, sumInt64(got.SharesCents), gross)
			}
		})
	}
}

func TestAllocateBpsSplit_ProRataAndRemainder(t *testing.T) {
	tests := []struct {
		name       string
		gross      int64
		tier       FeeTier
		weights    []int64
		wantFee    int64
		wantNet    int64
		wantShares []int64
	}{
		{
			name:       "retail with equal weights and remainder 2",
			gross:      10000,
			tier:       TierRetail,
			weights:    []int64{1, 1, 1},
			wantFee:    35,
			wantNet:    9965,
			wantShares: []int64{3322, 3322, 3321},
		},
		{
			name:       "internal with unequal weights and remainder 1",
			gross:      1000,
			tier:       TierInternal,
			weights:    []int64{1, 2, 3},
			wantFee:    0,
			wantNet:    1000,
			wantShares: []int64{167, 333, 500},
		},
		{
			name:       "zero gross cents",
			gross:      0,
			tier:       TierPlus,
			weights:    []int64{2, 3},
			wantFee:    0,
			wantNet:    0,
			wantShares: []int64{0, 0},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights)
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got.FeeCents != tc.wantFee {
				t.Errorf("FeeCents = %d, want %d", got.FeeCents, tc.wantFee)
			}
			if got.NetCents != tc.wantNet {
				t.Errorf("NetCents = %d, want %d", got.NetCents, tc.wantNet)
			}
			if len(got.SharesCents) != len(tc.weights) {
				t.Errorf("len(SharesCents) = %d, want %d", len(got.SharesCents), len(tc.weights))
			}
			if !slices.Equal(got.SharesCents, tc.wantShares) {
				t.Errorf("SharesCents = %v, want %v", got.SharesCents, tc.wantShares)
			}
			if sumInt64(got.SharesCents) != got.NetCents {
				t.Errorf("sum(SharesCents) = %d, want NetCents %d", sumInt64(got.SharesCents), got.NetCents)
			}
			if got.FeeCents+sumInt64(got.SharesCents) != tc.gross {
				t.Errorf("cent conservation failed: fee(%d) + shares(%d) != gross(%d)", got.FeeCents, sumInt64(got.SharesCents), tc.gross)
			}
		})
	}
}

func TestAllocateBpsSplit_Errors(t *testing.T) {
	tests := []struct {
		name    string
		gross   int64
		tier    FeeTier
		weights []int64
		wantErr error
	}{
		{
			name:    "negative gross cents",
			gross:   -1,
			tier:    TierRetail,
			weights: []int64{1},
			wantErr: ErrNegativeGrossCents,
		},
		{
			name:    "unknown fee tier",
			gross:   1000,
			tier:    FeeTier("gold"),
			weights: []int64{1},
			wantErr: ErrUnknownFeeTier,
		},
		{
			name:    "nil weights",
			gross:   1000,
			tier:    TierPrime,
			weights: nil,
			wantErr: ErrEmptyWeights,
		},
		{
			name:    "empty weights",
			gross:   1000,
			tier:    TierPrime,
			weights: []int64{},
			wantErr: ErrEmptyWeights,
		},
		{
			name:    "zero weight",
			gross:   1000,
			tier:    TierSovereign,
			weights: []int64{5, 0},
			wantErr: ErrNonPositiveWeight,
		},
		{
			name:    "negative weight",
			gross:   1000,
			tier:    TierSovereign,
			weights: []int64{5, -2},
			wantErr: ErrNonPositiveWeight,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights)
			if err == nil {
				t.Fatalf("expected error, got nil")
			}
			if !errors.Is(err, tc.wantErr) {
				t.Errorf("error = %v, want errors.Is(_, %v)", err, tc.wantErr)
			}
			if got.FeeCents != 0 || got.NetCents != 0 || got.SharesCents != nil {
				t.Errorf("expected zero-value SplitAllocation, got %+v", got)
			}
		})
	}
}
