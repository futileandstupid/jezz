package bpssplit

import "fmt"

// FeeTier identifies the basis-point fee schedule applied to a gross cent amount.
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

// SplitAllocation holds the exact cent breakdown of a basis-point fee deduction and pro-rata split.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

func validateAndSumWeights(weights []int64) (int64, error) {
	if len(weights) == 0 {
		return 0, fmt.Errorf("bpssplit: weights must be non-empty")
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

// AllocateBpsSplit deducts the tier's basis-point fee from grossCents and distributes
// the remaining net cents across weights using exact int64 arithmetic.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, fmt.Errorf("bpssplit: grossCents must be non-negative, got %d", grossCents)
	}
	bps, ok := tierBps[tier]
	if !ok {
		return SplitAllocation{}, fmt.Errorf("bpssplit: unknown fee tier %q", tier)
	}
	totalWeight, err := validateAndSumWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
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
