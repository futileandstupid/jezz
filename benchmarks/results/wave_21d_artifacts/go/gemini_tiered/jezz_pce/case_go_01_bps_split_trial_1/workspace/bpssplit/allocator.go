package bpssplit

import "errors"

// FeeTier identifies the fee schedule tier for basis-point fee calculation.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"
	TierPlus      FeeTier = "plus"
	TierPrime     FeeTier = "prime"
	TierSovereign FeeTier = "sovereign"
	TierInternal  FeeTier = "internal"
)

const bpsDenominator int64 = 10000

var ErrNegativeGross = errors.New("gross cents must be non-negative")
var ErrUnknownFeeTier = errors.New("unknown fee tier")
var ErrEmptyWeights = errors.New("weights must not be empty")
var ErrNonPositiveWeight = errors.New("all weights must be positive")
var ErrInvalidAllocation = errors.New("split allocation failed domain invariants")

// SplitAllocation holds the exact int64 fee, net amount, and per-recipient shares in cents.
type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

// Validate checks that t is one of the five supported FeeTier constants.
func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownFeeTier
	}
}

// Validate checks that a satisfies non-negativity and cent conservation invariants.
func (a SplitAllocation) Validate() error {
	if a.FeeCents < 0 || a.NetCents < 0 || len(a.SharesCents) == 0 {
		return ErrInvalidAllocation
	}
	var sum int64
	for i := range a.SharesCents {
		if a.SharesCents[i] < 0 {
			return ErrInvalidAllocation
		}
		sum += a.SharesCents[i]
	}
	if sum != a.NetCents {
		return ErrInvalidAllocation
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
			return 0, ErrNonPositiveWeight
		}
		total += w
	}
	return total, nil
}

// AllocateBpsSplit computes an exact int64 five-tier basis-point fee and pro-rata net cent split.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGross
	}
	bps, err := tierBps(tier)
	if err != nil {
		return SplitAllocation{}, err
	}
	weightSum, err := sumPositiveWeights(weights)
	if err != nil {
		return SplitAllocation{}, err
	}
	if weightSum <= 0 {
		return SplitAllocation{}, ErrNonPositiveWeight
	}
	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var baseSum int64
	for i, w := range weights {
		base := (netCents * w) / weightSum
		shares[i] = base
		baseSum += base
	}
	rem := netCents - baseSum
	for i := range shares {
		if int64(i) >= rem {
			break
		}
		shares[i]++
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
