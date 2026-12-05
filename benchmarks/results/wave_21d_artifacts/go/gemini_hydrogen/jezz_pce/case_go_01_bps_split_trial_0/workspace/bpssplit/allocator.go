package bpssplit

import (
	"errors"
	"fmt"
)

var (
	ErrNegativeGross     = errors.New("gross cents must be non-negative")
	ErrUnknownTier       = errors.New("unknown fee tier")
	ErrEmptyWeights      = errors.New("weights must not be empty")
	ErrNonPositiveWeight = errors.New("weight must be positive")
	ErrInvalidAllocation = errors.New("split allocation failed domain bounds")
)

const bpsDenominator int64 = 10000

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
		return ErrUnknownTier
	}
}

type SplitAllocation struct {
	FeeCents    int64
	NetCents    int64
	SharesCents []int64
}

func (a SplitAllocation) Validate() error {
	if a.FeeCents < 0 || a.NetCents < 0 || len(a.SharesCents) == 0 {
		return ErrInvalidAllocation
	}
	var sum int64
	for _, s := range a.SharesCents {
		if s < 0 {
			return ErrInvalidAllocation
		}
		sum += s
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
		return 0, ErrUnknownTier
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

func distributeNetShares(netCents int64, weights []int64, weightSum int64) ([]int64, error) {
	if weightSum <= 0 {
		return nil, ErrNonPositiveWeight
	}
	shares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		base := (netCents * weights[i]) / weightSum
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

// AllocateBpsSplit computes the exact int64 basis-point fee and pro-rata net shares.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGross
	}
	if len(weights) == 0 {
		return SplitAllocation{}, ErrEmptyWeights
	}
	bps, err := tierBps(tier)
	if err != nil {
		return SplitAllocation{}, fmt.Errorf("resolve fee tier: %w", err)
	}
	weightSum, err := sumPositiveWeights(weights)
	if err != nil {
		return SplitAllocation{}, fmt.Errorf("sum weights: %w", err)
	}
	feeCents := (grossCents * bps) / bpsDenominator
	netCents := grossCents - feeCents
	shares, err := distributeNetShares(netCents, weights, weightSum)
	if err != nil {
		return SplitAllocation{}, fmt.Errorf("distribute shares: %w", err)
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
