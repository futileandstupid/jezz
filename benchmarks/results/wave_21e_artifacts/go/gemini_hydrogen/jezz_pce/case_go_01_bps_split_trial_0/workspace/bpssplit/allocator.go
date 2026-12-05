package bpssplit

import "errors"

var (
	ErrNegativeGrossCents = errors.New("gross cents must be non-negative")
	ErrUnknownFeeTier     = errors.New("unknown fee tier")
	ErrEmptyWeights       = errors.New("weights must not be empty")
	ErrNonPositiveWeight  = errors.New("weights must be positive")
	ErrInvalidAllocation  = errors.New("split allocation failed domain bounds")
)

const bpsDenominator int64 = 10000

// FeeTier identifies a basis-point fee tier for split allocation.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"
	TierPlus      FeeTier = "plus"
	TierPrime     FeeTier = "prime"
	TierSovereign FeeTier = "sovereign"
	TierInternal  FeeTier = "internal"
)

// Validate checks that the FeeTier is one of the five supported tiers.
func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownFeeTier
	}
}

// SplitAllocation holds the exact int64 fee, net, and per-share cent amounts.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// Validate checks that the SplitAllocation fields are non-negative and conserve cents.
func (s SplitAllocation) Validate() error {
	if s.FeeCents < 0 || s.NetCents < 0 || len(s.SharesCents) == 0 {
		return ErrInvalidAllocation
	}
	var sum int64
	for _, share := range s.SharesCents {
		if share < 0 {
			return ErrInvalidAllocation
		}
		sum += share
	}
	if sum != s.NetCents {
		return ErrInvalidAllocation
	}
	return nil
}

func tierBasisPoints(tier FeeTier) (int64, error) {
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
	var total int64
	for _, w := range weights {
		if w <= 0 {
			return 0, ErrNonPositiveWeight
		}
		total += w
	}
	return total, nil
}

// AllocateBpsSplit computes an exact int64 basis-point fee and proportional weighted shares.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGrossCents
	}
	if len(weights) == 0 {
		return SplitAllocation{}, ErrEmptyWeights
	}
	bps, err := tierBasisPoints(tier)
	if err != nil {
		return SplitAllocation{}, err
	}
	totalWeight, err := sumPositiveWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
	}
	if totalWeight <= 0 {
		return SplitAllocation{}, ErrNonPositiveWeight
	}
	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var sumBase int64
	for idx, w := range weights {
		base := (netCents * w) / totalWeight
		shares[idx] = base
		sumBase += base
	}
	rem := netCents - sumBase
	for idx := int64(0); idx < rem; idx++ {
		shares[idx]++
	}
	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
