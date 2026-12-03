package bpssplit

import "errors"

const bpsDenominator int64 = 10_000

var (
	// ErrNegativeGrossCents indicates a negative gross amount was provided.
	ErrNegativeGrossCents = errors.New("gross cents must be non-negative")
	// ErrUnknownFeeTier indicates an unrecognized fee tier was provided.
	ErrUnknownFeeTier = errors.New("unknown fee tier")
	// ErrEmptyWeights indicates an empty weights slice was provided.
	ErrEmptyWeights = errors.New("weights must not be empty")
	// ErrNonPositiveWeight indicates a weight less than or equal to zero was provided.
	ErrNonPositiveWeight = errors.New("weight must be positive")
	// ErrInvalidSplitAllocation indicates a SplitAllocation violates domain bounds.
	ErrInvalidSplitAllocation = errors.New("split allocation failed domain bounds")
)

// FeeTier identifies one of the five supported fee schedule tiers.
type FeeTier string

const (
	// TierRetail applies a 35 bps fee.
	TierRetail FeeTier = "retail"
	// TierPlus applies a 20 bps fee.
	TierPlus FeeTier = "plus"
	// TierPrime applies a 10 bps fee.
	TierPrime FeeTier = "prime"
	// TierSovereign applies a 3 bps fee.
	TierSovereign FeeTier = "sovereign"
	// TierInternal applies a 0 bps fee.
	TierInternal FeeTier = "internal"
)

// Validate checks that the FeeTier is one of the five defined tier constants.
func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownFeeTier
	}
}

// SplitAllocation holds the exact int64 fee, net amount, and per-share cent allocations.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// Validate checks that FeeCents, NetCents, and all SharesCents are non-negative and conserved.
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

// AllocateBpsSplit computes an exact int64 basis-point fee and distributes net cents across positive weights.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGrossCents
	}
	bps, err := tierBps(tier)
	if err != nil {
		return SplitAllocation{}, err
	}
	totalWeights, err := sumPositiveWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
	}
	if totalWeights == 0 {
		return SplitAllocation{}, ErrNonPositiveWeight
	}
	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		base := (netCents * weights[i]) / totalWeights
		shares[i] = base
		baseSum += base
	}
	rem := netCents - baseSum
	for i := int64(0); i < rem && i < int64(len(shares)); i++ {
		shares[i]++
	}
	return SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}, nil
}
