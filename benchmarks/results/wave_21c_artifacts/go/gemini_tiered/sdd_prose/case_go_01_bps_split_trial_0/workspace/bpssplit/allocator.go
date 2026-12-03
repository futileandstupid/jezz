package bpssplit

import (
	"errors"
	"fmt"
)

// FeeTier identifies a fee schedule tier in basis points.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

const bpsDenominator int64 = 10_000

var tierBps = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}

// SplitAllocation holds the exact integer cent breakdown of a fee deduction and pro-rata split.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// AllocateBpsSplit deducts a tier-based basis-point fee from grossCents and splits
// the remaining net cents pro-rata across positive weights, distributing any
// remainder cents deterministically as +1 to prefix indices 0 .. rem-1.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, fmt.Errorf("grossCents must be non-negative, got %d", grossCents)
	}

	bps, ok := tierBps[tier]
	if !ok {
		return SplitAllocation{}, fmt.Errorf("unknown fee tier %q", tier)
	}

	if len(weights) == 0 {
		return SplitAllocation{}, errors.New("weights must be non-empty")
	}

	var totalWeight int64
	for i, w := range weights {
		if w <= 0 {
			return SplitAllocation{}, fmt.Errorf("weights[%d] must be positive, got %d", i, w)
		}
		totalWeight += w
	}

	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents

	shares := make([]int64, len(weights))
	var baseSum int64
	for i, w := range weights {
		base := (netCents * w) / totalWeight
		shares[i] = base
		baseSum += base
	}

	rem := netCents - baseSum
	for i := int64(0); i < rem; i++ {
		shares[i]++
	}

	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
