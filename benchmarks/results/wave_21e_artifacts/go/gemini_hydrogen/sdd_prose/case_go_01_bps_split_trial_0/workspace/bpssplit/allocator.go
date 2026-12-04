package bpssplit

import (
	"errors"
	"fmt"
)

// FeeTier identifies a basis-points fee schedule.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the exact cent breakdown of a basis-points fee split.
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

func validateAndSumWeights(weights []int64) (int64, error) {
	if len(weights) == 0 {
		return 0, errors.New("weights must contain at least one positive weight")
	}
	var totalWeight int64
	for i, w := range weights {
		if w <= 0 {
			return 0, fmt.Errorf("weight at index %d must be positive, got %d", i, w)
		}
		totalWeight += w
	}
	return totalWeight, nil
}

func distributeProRata(netCents int64, weights []int64, totalWeight int64) []int64 {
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
	return shares
}

// AllocateBpsSplit deducts the tier basis-points fee from grossCents and distributes
// the remaining net cents pro-rata across weights with exact cent conservation.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, fmt.Errorf("grossCents must be non-negative, got %d", grossCents)
	}
	bps, ok := tierBpsRates[tier]
	if !ok {
		return SplitAllocation{}, fmt.Errorf("unknown fee tier %q", tier)
	}
	totalWeight, err := validateAndSumWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
	}

	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents
	shares := distributeProRata(netCents, weights, totalWeight)

	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
