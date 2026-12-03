package bpssplit

import "errors"

const (
	TierRetail    FeeTier = "retail"
	TierPlus      FeeTier = "plus"
	TierPrime     FeeTier = "prime"
	TierSovereign FeeTier = "sovereign"
	TierInternal  FeeTier = "internal"

	BpsDenominator int64 = 10_000
)

var (
	ErrNegativeGrossCents     = errors.New("gross cents must be non-negative")
	ErrUnknownFeeTier         = errors.New("unknown fee tier")
	ErrEmptyWeights           = errors.New("weights must not be empty")
	ErrNonPositiveWeight      = errors.New("weight must be positive")
	ErrInvalidSplitAllocation = errors.New("split allocation failed domain bounds")
)

type FeeTier string

func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownFeeTier
	}
}

type SplitAllocation struct {
	FeeCents    int64   `json:"fee_cents"`
	NetCents    int64   `json:"net_cents"`
	SharesCents []int64 `json:"shares_cents"`
}

func (a SplitAllocation) Validate() error {
	if a.FeeCents < 0 || a.NetCents < 0 {
		return ErrInvalidSplitAllocation
	}
	if len(a.SharesCents) == 0 {
		return ErrEmptyWeights
	}
	var totalShares int64
	for i := range a.SharesCents {
		share := a.SharesCents[i]
		if share < 0 {
			return ErrInvalidSplitAllocation
		}
		totalShares += share
	}
	if totalShares != a.NetCents {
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
	for i := range weights {
		w := weights[i]
		if w <= 0 {
			return 0, ErrNonPositiveWeight
		}
		total += w
	}
	return total, nil
}

func distributeNetCents(netCents int64, weights []int64, weightSum int64) ([]int64, error) {
	if weightSum <= 0 {
		return nil, ErrNonPositiveWeight
	}
	shares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		share := (netCents * weights[i]) / weightSum
		shares[i] = share
		baseSum += share
	}
	rem := netCents - baseSum
	for i := range shares {
		if int64(i) < rem {
			shares[i]++
		}
	}
	return shares, nil
}

func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGrossCents
	}
	if len(weights) == 0 {
		return SplitAllocation{}, ErrEmptyWeights
	}
	bps, err := tierBps(tier)
	if err != nil {
		return SplitAllocation{}, err
	}
	weightSum, err := sumPositiveWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
	}
	feeCents := (grossCents * bps) / BpsDenominator
	netCents := grossCents - feeCents
	shares, err := distributeNetCents(netCents, weights, weightSum)
	if err != nil {
		return SplitAllocation{}, err
	}
	alloc := SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}
	if err := alloc.Validate(); err != nil {
		return SplitAllocation{}, err
	}
	return alloc, nil
}
