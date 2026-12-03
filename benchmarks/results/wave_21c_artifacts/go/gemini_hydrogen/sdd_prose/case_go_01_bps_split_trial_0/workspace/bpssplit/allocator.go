package bpssplit

import (
	"errors"
	"fmt"
)

// FeeTier identifies a named platform fee schedule in basis points.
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

// SplitAllocation holds the exact fee, net amount, and per-recipient cent shares.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

func lookupTierBps(tier FeeTier) (int64, error) {
	bps, ok := tierBps[tier]
	if !ok {
		return 0, fmt.Errorf("bpssplit: unknown fee tier %q", tier)
	}
	return bps, nil
}

func validateAndSumWeights(weights []int64) (int64, error) {
	if len(weights) == 0 {
		return 0, errors.New("bpssplit: weights must not be empty")
	}
	var totalWeight int64
	for i, w := range weights {
		if w <= 0 {
			return 0, fmt.Errorf("bpssplit: weight at index %d must be positive, got %d", i, w)
		}
		totalWeight += w
	}
	return totalWeight, nil
}

func distributeProRata(netCents int64, weights []int64, totalWeight int64) []int64 {
	shares := make([]int64, len(weights))
	if netCents == 0 {
		return shares
	}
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

// AllocateBpsSplit computes the basis-points fee for grossCents under tier and
// distributes the remaining net cents across weights using deterministic +1 cent
// prefix remainder allocation.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)
	}
	bps, err := lookupTierBps(tier)
	if err != nil {
		return SplitAllocation{}, err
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
