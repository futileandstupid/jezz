package bpssplit

import (
	"errors"
	"fmt"
)

// FeeTier identifies one of the five basis-point fee schedules.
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
	ErrInvalidWeight     = errors.New("each weight must be positive")
	ErrInvalidAllocation = errors.New("split allocation violates invariants")
)

// Validate verifies that the fee tier matches a known schedule constant.
func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownFeeTier
	}
}

// SplitAllocation holds the exact int64 fee, net amount, and per-weight shares in cents.
type SplitAllocation struct {
	FeeCents    int64   `json:"fee_cents"`
	NetCents    int64   `json:"net_cents"`
	SharesCents []int64 `json:"shares_cents"`
}

// Validate verifies non-negativity and conservation of NetCents across SharesCents.
func (s SplitAllocation) Validate() error {
	if s.FeeCents < 0 || s.NetCents < 0 || len(s.SharesCents) == 0 {
		return ErrInvalidAllocation
	}
	var sum int64
	for i := range s.SharesCents {
		share := s.SharesCents[i]
		if share < 0 {
			return ErrInvalidAllocation
		}
		sum += share
	}
	if sum != s.NetCents {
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
		w := weights[i]
		if w <= 0 {
			return 0, ErrInvalidWeight
		}
		total += w
	}
	if total <= 0 {
		return 0, ErrInvalidWeight
	}
	return total, nil
}

// AllocateBpsSplit computes the exact int64 fee, net amount, and pro-rata shares for a tier.
func AllocateBpsSplit(grossCents int64, tier FeeTier, weights []int64) (SplitAllocation, error) {
	if grossCents < 0 {
		return SplitAllocation{}, ErrNegativeGross
	}
	bps, err := tierBps(tier)
	if err != nil {
		return SplitAllocation{}, fmt.Errorf("allocate bps split: %w", err)
	}
	totalWeight, err := sumPositiveWeights(weights)
	if err != nil {
		return SplitAllocation{}, fmt.Errorf("allocate bps split: %w", err)
	}
	feeCents := (grossCents * bps) / BpsDenominator
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		base := (netCents * weights[i]) / totalWeight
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
		return SplitAllocation{}, fmt.Errorf("allocate bps split: %w", err)
	}
	return alloc, nil
}
