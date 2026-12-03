package bpssplit

import (
	"errors"
	"fmt"
)

var (
	ErrNegativeGross     = errors.New("gross cents must be non-negative")
	ErrUnknownFeeTier    = errors.New("unknown fee tier")
	ErrEmptyWeights      = errors.New("weights must not be empty")
	ErrNonPositiveWeight = errors.New("weight must be positive")
	ErrInvalidAllocation = errors.New("split allocation failed domain validation")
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

func (a SplitAllocation) Validate() error {
	if a.FeeCents < 0 || a.NetCents < 0 || len(a.SharesCents) == 0 {
		return ErrInvalidAllocation
	}
	var sum int64
	for idx := range a.SharesCents {
		if a.SharesCents[idx] < 0 {
			return ErrInvalidAllocation
		}
		sum += a.SharesCents[idx]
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
	for idx := range weights {
		if weights[idx] <= 0 {
			return 0, ErrNonPositiveWeight
		}
		total += weights[idx]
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
	if totalWeight == 0 {
		return SplitAllocation{}, ErrNonPositiveWeight
	}
	feeCents := (grossCents * bps) / 10000
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var distributed int64
	for idx := range weights {
		base := (netCents * weights[idx]) / totalWeight
		shares[idx] = base
		distributed += base
	}
	rem := netCents - distributed
	for idx := range shares {
		if int64(idx) >= rem {
			break
		}
		shares[idx]++
	}
	alloc := SplitAllocation{
		FeeCents:    feeCents,
		NetCents:    netCents,
		SharesCents: shares,
	}
	if err := alloc.Validate(); err != nil {
		return SplitAllocation{}, fmt.Errorf("validate split allocation: %w", err)
	}
	return alloc, nil
}
