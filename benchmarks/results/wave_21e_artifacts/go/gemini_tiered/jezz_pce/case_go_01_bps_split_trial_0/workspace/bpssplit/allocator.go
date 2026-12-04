package bpssplit

import "errors"

const (
	BpsDenominator int64 = 10_000
	BpsRetail      int64 = 35
	BpsPlus        int64 = 20
	BpsPrime       int64 = 10
	BpsSovereign   int64 = 3
	BpsInternal    int64 = 0
)

var (
	ErrNegativeGross          = errors.New("gross cents must be non-negative")
	ErrUnknownFeeTier         = errors.New("unknown fee tier")
	ErrEmptyWeights           = errors.New("weights must not be empty")
	ErrNonPositiveWeight      = errors.New("all weights must be positive")
	ErrInvalidSplitAllocation = errors.New("invalid split allocation")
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
	FeeCents    int64   `json:"fee_cents"`
	NetCents    int64   `json:"net_cents"`
	SharesCents []int64 `json:"shares_cents"`
}

func (s SplitAllocation) Validate() error {
	if s.FeeCents < 0 || s.NetCents < 0 || len(s.SharesCents) == 0 {
		return ErrInvalidSplitAllocation
	}
	var sum int64
	for i := range s.SharesCents {
		if s.SharesCents[i] < 0 {
			return ErrInvalidSplitAllocation
		}
		sum += s.SharesCents[i]
	}
	if sum != s.NetCents {
		return ErrInvalidSplitAllocation
	}
	return nil
}

func tierBps(tier FeeTier) (int64, error) {
	switch tier {
	case TierRetail:
		return BpsRetail, nil
	case TierPlus:
		return BpsPlus, nil
	case TierPrime:
		return BpsPrime, nil
	case TierSovereign:
		return BpsSovereign, nil
	case TierInternal:
		return BpsInternal, nil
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
	if total <= 0 {
		return 0, ErrNonPositiveWeight
	}
	return total, nil
}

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
	feeCents := (grossCents * bps) / BpsDenominator
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		shares[i] = (netCents * weights[i]) / totalWeight
		baseSum += shares[i]
	}
	rem := netCents - baseSum
	for i := range shares {
		if int64(i) < rem {
			shares[i]++
		}
	}
	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
