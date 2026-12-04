package bpssplit

import "fmt"

// FeeTier represents a platform fee tier with an associated basis-points rate.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"    // 35 bps
	TierPlus      FeeTier = "plus"      // 20 bps
	TierPrime     FeeTier = "prime"     // 10 bps
	TierSovereign FeeTier = "sovereign" // 3 bps
	TierInternal  FeeTier = "internal"  // 0 bps
)

// SplitAllocation holds the computed platform fee, net amount, and per-recipient shares in cents.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

const bpsDenominator int64 = 10_000

var feeTierBps = map[FeeTier]int64{
	TierRetail:    35,
	TierPlus:      20,
	TierPrime:     10,
	TierSovereign: 3,
	TierInternal:  0,
}

// AllocateBpsSplit computes the basis-points platform fee and pro-rata net cent shares
// across weighted recipients using exact int64 arithmetic.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, fmt.Errorf("grossCents must be non-negative: got %d", grossCents)
	}

	bps, ok := feeTierBps[tier]
	if !ok {
		return SplitAllocation{}, fmt.Errorf("unknown fee tier %q", tier)
	}

	if len(weights) == 0 {
		return SplitAllocation{}, fmt.Errorf("weights must contain at least one element")
	}

	var totalWeight int64
	for i, w := range weights {
		if w <= 0 {
			return SplitAllocation{}, fmt.Errorf("weights[%d] must be positive: got %d", i, w)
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
