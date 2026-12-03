package bpssplit

import "errors"

var (
	ErrNegativeGrossCents = errors.New("gross cents must not be negative")
	ErrUnknownFeeTier     = errors.New("unknown fee tier")
	ErrEmptyWeights       = errors.New("weights must not be empty")
	ErrNonPositiveWeight  = errors.New("all weights must be positive")
)

const bpsDenominator int64 = 10_000

// FeeTier identifies one of the five supported basis-point fee schedules.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"
	TierPlus      FeeTier = "plus"
	TierPrime     FeeTier = "prime"
	TierSovereign FeeTier = "sovereign"
	TierInternal  FeeTier = "internal"
)

// SplitAllocation holds the fee, net distributable amount, and per-weight shares in cents.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

func tierBps(tier FeeTier) (int64, error) {
	switch tier {
	case TierRetail:
		return 35, nil
	case TierPlus:
		return 20, nil
	case TierPrime:
		return 10, nil
	case TierSovereign:
		return 3, nil
	case TierInternal:
		return 0, nil
	default:
		return 0, ErrUnknownFeeTier
	}
}

func sumPositiveWeights(weights []int64) (int64, error) {
	if len(weights) == 0 {
		return 0, ErrEmptyWeights
	}
	var total int64
	for i := range weights {
		if weights[i] <= 0 {
			return 0, ErrNonPositiveWeight
		}
		total += weights[i]
	}
	return total, nil
}

// AllocateBpsSplit computes the basis-point fee and distributes the net cents across positive weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGrossCents
	}
	bps, err := tierBps(tier)
	if err != nil {
		return SplitAllocation{}, err
	}
	totalWeight, err := sumPositiveWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
	}
	if totalWeight == 0 {
		return SplitAllocation{}, ErrNonPositiveWeight
	}

	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var sumBase int64
	for i := range weights {
		base := (netCents * weights[i]) / totalWeight
		shares[i] = base
		sumBase += base
	}
	rem := netCents - sumBase
	for i := int64(0); i < rem && i < int64(len(shares)); i++ {
		shares[i]++
	}
	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
