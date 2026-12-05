package bpssplit

import (
	"errors"
	"fmt"
)

const bpsDenominator int64 = 10_000

// FeeTier identifies the fee schedule tier applied to a gross cent amount.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown after fee deduction and pro-rata splitting.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

var (
	// ErrNegativeGrossCents is returned when grossCents is negative.
	ErrNegativeGrossCents = errors.New("grossCents must be non-negative")
	// ErrUnknownFeeTier is returned when tier is not a recognized FeeTier.
	ErrUnknownFeeTier = errors.New("unknown fee tier")
	// ErrEmptyWeights is returned when weights is nil or empty.
	ErrEmptyWeights = errors.New("weights must not be empty")
	// ErrNonPositiveWeight is returned when any weight element is <= 0.
	ErrNonPositiveWeight = errors.New("weights must all be positive")
)

var tierBpsRates = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}

// AllocateBpsSplit deducts the tier basis-point fee from grossCents and distributes
// the remaining net cents across recipients proportionally to weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, fmt.Errorf("%w: got %d", ErrNegativeGrossCents, grossCents)
	}

	bps, ok := tierBpsRates[tier]
	if !ok {
		return SplitAllocation{}, fmt.Errorf("%w: %q", ErrUnknownFeeTier, tier)
	}

	if len(weights) == 0 {
		return SplitAllocation{}, ErrEmptyWeights
	}

	var totalWeight int64
	for i, w := range weights {
		if w <= 0 {
			return SplitAllocation{}, fmt.Errorf("%w: index %d has value %d", ErrNonPositiveWeight, i, w)
		}
		totalWeight += w
	}

	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents

	shares := make([]int64, len(weights))
	var allocated int64
	for i, w := range weights {
		base := (netCents * w) / totalWeight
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
