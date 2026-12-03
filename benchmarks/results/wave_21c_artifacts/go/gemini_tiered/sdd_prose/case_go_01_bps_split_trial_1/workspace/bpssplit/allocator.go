package bpssplit

import (
	"errors"
	"fmt"
)

// FeeTier identifies a fee schedule tier for basis-point fee calculation.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown of a gross amount into
// the deducted fee, remaining net amount, and per-recipient shares.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

const bpsDenominator int64 = 10_000

var tierBpsRates = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}

// AllocateBpsSplit deducts the tier's basis-point fee from grossCents and
// distributes the resulting net cents across recipients in proportion to weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)
	}

	bps, ok := tierBpsRates[tier]
	if !ok {
		return SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)
	}

	if len(weights) == 0 {
		return SplitAllocation{}, errors.New("bpssplit: weights must not be empty")
	}

	var totalWeight int64
	for i, w := range weights {
		if w <= 0 {
			return SplitAllocation{}, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)
		}
		totalWeight += w
	}

	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents

	shares := make([]int64, len(weights))
	var sumBase int64
	for i, w := range weights {
		base := (netCents * w) / totalWeight
		shares[i] = base
		sumBase += base
	}

	rem := netCents - sumBase
	for i := int64(0); i < rem; i++ {
		shares[i]++
	}

	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
