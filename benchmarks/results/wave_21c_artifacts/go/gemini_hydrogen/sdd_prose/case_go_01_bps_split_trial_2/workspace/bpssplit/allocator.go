package bpssplit

import (
	"errors"
	"fmt"
)

// FeeTier identifies a platform fee schedule tier.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact-cent breakdown of a gross amount.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

const bpsDenominator int64 = 10_000

var tierBps = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}

var (
	ErrNegativeGrossCents = errors.New("grossCents must be non-negative")
	ErrUnknownFeeTier     = errors.New("unknown fee tier")
	ErrEmptyWeights       = errors.New("weights must not be empty")
	ErrNonPositiveWeight  = errors.New("weight must be positive")
)

// AllocateBpsSplit deducts the tier basis-points fee from grossCents and
// distributes the resulting net cents pro-rata across weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGrossCents
	}

	bps, ok := tierBps[tier]
	if !ok {
		return SplitAllocation{}, fmt.Errorf("%w: %q", ErrUnknownFeeTier, tier)
	}

	if len(weights) == 0 {
		return SplitAllocation{}, ErrEmptyWeights
	}

	var sumWeights int64
	for i, w := range weights {
		if w <= 0 {
			return SplitAllocation{}, fmt.Errorf("%w at index %d: %d", ErrNonPositiveWeight, i, w)
		}
		sumWeights += w
	}

	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents

	shares := make([]int64, len(weights))
	var allocated int64
	for i, w := range weights {
		base := (netCents * w) / sumWeights
		shares[i] = base
		allocated += base
	}

	rem := netCents - allocated
	for i := int64(0); i < rem; i++ {
		shares[i]++
	}

	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
