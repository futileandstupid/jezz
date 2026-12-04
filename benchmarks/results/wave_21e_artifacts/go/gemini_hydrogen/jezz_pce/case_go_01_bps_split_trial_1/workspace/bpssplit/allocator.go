package bpssplit

import "errors"

var (
	ErrNegativeGrossCents     = errors.New("grossCents must be non-negative")
	ErrUnknownFeeTier         = errors.New("unknown fee tier")
	ErrEmptyWeights           = errors.New("weights must not be empty")
	ErrNonPositiveWeight      = errors.New("weights must be positive")
	ErrInvalidSplitAllocation = errors.New("split allocation failed domain bounds")
)

type FeeTier string

const (
	TierRetail    FeeTier = "retail"
	TierPlus      FeeTier = "plus"
	TierPrime     FeeTier = "prime"
	TierSovereign FeeTier = "sovereign"
	TierInternal  FeeTier = "internal"
)

func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownFeeTier
	}
}

type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

func (s SplitAllocation) Validate() error {
	if s.FeeCents < 0 || s.NetCents < 0 || len(s.SharesCents) == 0 {
		return ErrInvalidSplitAllocation
	}
	for i := range s.SharesCents {
		if s.SharesCents[i] < 0 {
			return ErrInvalidSplitAllocation
		}
	}
	return nil
}

func bpsForTier(tier FeeTier) (int64, error) {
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

// AllocateBpsSplit computes exact int64 tier fees and proportional net shares.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGrossCents
	}
	bps, err := bpsForTier(tier)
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
	feeCents := (grossCents * bps) / 10_000
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var distributed int64
	for i := range weights {
		base := (netCents * weights[i]) / totalWeight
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
