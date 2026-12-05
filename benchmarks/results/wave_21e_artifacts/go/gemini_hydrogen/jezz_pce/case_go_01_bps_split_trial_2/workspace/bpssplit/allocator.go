package bpssplit

import "errors"

const bpsDenominator int64 = 10_000

var (
	ErrNegativeGrossCents = errors.New("gross cents must be non-negative")
	ErrUnknownFeeTier     = errors.New("unknown fee tier")
	ErrEmptyWeights       = errors.New("weights must not be empty")
	ErrNonPositiveWeight  = errors.New("all weights must be positive")
)

// FeeTier identifies the basis-point fee schedule applied to gross cents.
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

// SplitAllocation holds the exact int64 fee, net amount, and per-weight share cents.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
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

func sumWeights(weights []int64) (int64, error) {
	if len(weights) == 0 {
		return 0, ErrEmptyWeights
	}
	var total int64
	for _, w := range weights {
		if w <= 0 {
			return 0, ErrNonPositiveWeight
		}
		total += w
	}
	return total, nil
}

func distributeNetCents(netCents int64, weights []int64, totalWeight int64) ([]int64, error) {
	if totalWeight <= 0 {
		return nil, ErrNonPositiveWeight
	}
	shares := make([]int64, len(weights))
	var baseSum int64
	for i, w := range weights {
		base := (netCents * w) / totalWeight
		shares[i] = base
		baseSum += base
	}
	rem := netCents - baseSum
	for i := range shares {
		if int64(i) < rem {
			shares[i]++
		}
	}
	return shares, nil
}

// AllocateBpsSplit computes exact int64 fee, net amount, and pro-rata weight shares.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGrossCents
	}
	if len(weights) == 0 {
		return SplitAllocation{}, ErrEmptyWeights
	}
	bps, err := bpsForTier(tier)
	if err != nil {
		return SplitAllocation{}, err
	}
	totalWeight, err := sumWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
	}
	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents
	shares, err := distributeNetCents(netCents, weights, totalWeight)
	if err != nil {
		return SplitAllocation{}, err
	}
	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
