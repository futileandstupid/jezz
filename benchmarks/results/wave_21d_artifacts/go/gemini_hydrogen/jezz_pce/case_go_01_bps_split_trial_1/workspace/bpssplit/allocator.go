package bpssplit

import "errors"

const bpsDenominator int64 = 10000

var (
	ErrNegativeGross          = errors.New("gross cents must be non-negative")
	ErrUnknownFeeTier         = errors.New("unknown fee tier")
	ErrEmptyWeights           = errors.New("weights must not be empty")
	ErrInvalidWeight          = errors.New("weight must be positive")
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
	var sum int64
	for _, share := range s.SharesCents {
		if share < 0 {
			return ErrInvalidSplitAllocation
		}
		sum += share
	}
	if sum != s.NetCents {
		return ErrInvalidSplitAllocation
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
		return 0, ErrUnknownFeeTier
	}
}

func sumPositiveWeights(weights []int64) (int64, error) {
	if len(weights) == 0 {
		return 0, ErrEmptyWeights
	}
	var total int64
	for _, w := range weights {
		if w <= 0 {
			return 0, ErrInvalidWeight
		}
		total += w
	}
	return total, nil
}

func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGross
	}
	if len(weights) == 0 {
		return SplitAllocation{}, ErrEmptyWeights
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
		return SplitAllocation{}, ErrInvalidWeight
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
	for i := int64(0); i < rem && i < int64(len(shares)); i++ {
		shares[i]++
	}

	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
