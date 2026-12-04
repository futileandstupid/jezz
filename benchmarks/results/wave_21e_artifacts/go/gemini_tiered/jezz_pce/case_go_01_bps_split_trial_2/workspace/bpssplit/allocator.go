package bpssplit

import (
	"errors"
	"fmt"
)

// FeeTier identifies a basis-point fee schedule tier.
type FeeTier string

const (
	TierRetail    FeeTier = "retail"
	TierPlus      FeeTier = "plus"
	TierPrime     FeeTier = "prime"
	TierSovereign FeeTier = "sovereign"
	TierInternal  FeeTier = "internal"
)

const (
	BpsDenominator int64 = 10_000
	BpsRetail      int64 = 35
	BpsPlus        int64 = 20
	BpsPrime       int64 = 10
	BpsSovereign   int64 = 3
	BpsInternal    int64 = 0
)

var (
	ErrNegativeGross     = errors.New("gross cents must be non-negative")
	ErrUnknownFeeTier    = errors.New("unknown fee tier")
	ErrEmptyWeights      = errors.New("weights must not be empty")
	ErrNonPositiveWeight = errors.New("weight must be positive")
	ErrInvalidAllocation = errors.New("split allocation failed domain bounds")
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

// SplitAllocation holds the exact int64 fee, net amount, and per-recipient shares in cents.
type SplitAllocation struct {
	FeeCents    int64   `json:"fee_cents"`
	NetCents    int64   `json:"net_cents"`
	SharesCents []int64 `json:"shares_cents"`
}

// Validate checks that SplitAllocation satisfies non-negativity and conservation of cents.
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
	return total, nil
}

// AllocateBpsSplit computes an exact int64 fee and net split across positive weights.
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
	feeCents := (grossCents * bps) / BpsDenominator
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		base := (netCents * weights[i]) / weightSum
		shares[i] = base
		baseSum += base
	}
	rem := netCents - baseSum
	for i := int64(0); i < rem && i < int64(len(shares)); i++ {
		shares[i]++
	}
	alloc := SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}
	if err := alloc.Validate(); err != nil {
		return SplitAllocation{}, fmt.Errorf("validate allocation: %w", err)
	}
	return alloc, nil
}
