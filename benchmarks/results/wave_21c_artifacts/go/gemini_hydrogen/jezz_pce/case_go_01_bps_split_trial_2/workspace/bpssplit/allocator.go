package bpssplit

import "errors"

var (
	ErrNegativeGross        = errors.New("gross cents must be non-negative")
	ErrUnknownTier          = errors.New("unknown fee tier")
	ErrEmptyWeights         = errors.New("weights must not be empty")
	ErrNonPositiveWeight    = errors.New("all weights must be positive")
	ErrInvalidSplitCents    = errors.New("split allocation cents must be non-negative")
	ErrInvalidSplitShareSum = errors.New("split allocation shares must not be empty")
)

// FeeTier identifies one of the five supported basis-point fee schedules.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"
	TierPlus      FeeTier = "plus"
	TierPrime     FeeTier = "prime"
	TierSovereign FeeTier = "sovereign"
	TierInternal  FeeTier = "internal"
)

// Validate verifies that the FeeTier is one of the five defined tier constants.
func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownTier
	}
}

// SplitAllocation holds the exact integer fee, net amount, and per-share cents.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// Validate verifies that SplitAllocation has non-negative amounts and shares.
func (s SplitAllocation) Validate() error {
	if s.FeeCents < 0 || s.NetCents < 0 {
		return ErrInvalidSplitCents
	}
	if len(s.SharesCents) == 0 {
		return ErrInvalidSplitShareSum
	}
	var sum int64
	for _, share := range s.SharesCents {
		if share < 0 {
			return ErrInvalidSplitCents
		}
		sum += share
	}
	if sum != s.NetCents {
		return ErrInvalidSplitShareSum
	}
	return nil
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
		return 0, ErrUnknownTier
	}
}

func sumPositiveWeights(weights []int64) (int64, error) {
	if len(weights) == 0 {
		return 0, ErrEmptyWeights
	}
	var totalWeight int64
	for _, w := range weights {
		if w <= 0 {
			return 0, ErrNonPositiveWeight
		}
		totalWeight += w
	}
	return totalWeight, nil
}

// AllocateBpsSplit computes an exact int64 five-tier basis-point fee and weighted share split.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGross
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

	feeCents := (grossCents * bps) / 10000
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var distributed int64
	for i, w := range weights {
		base := (netCents * w) / totalWeight
		shares[i] = base
		distributed += base
	}
	rem := netCents - distributed
	for i := int64(0); i < rem && i < int64(len(shares)); i++ {
		shares[i]++
	}

	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
