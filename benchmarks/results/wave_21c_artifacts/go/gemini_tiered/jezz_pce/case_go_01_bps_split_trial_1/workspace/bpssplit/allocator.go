package bpssplit

import (
	"errors"
	"fmt"
)

const bpsDivisor int64 = 10_000

// FeeTier identifies the basis-point fee schedule tier applied to a gross amount.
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

var (
	// ErrNegativeGross indicates a negative gross cent amount.
	ErrNegativeGross = errors.New("gross cents must be non-negative")
	// ErrUnknownFeeTier indicates an unrecognized FeeTier value.
	ErrUnknownFeeTier = errors.New("unknown fee tier")
	// ErrEmptyWeights indicates an empty weight slice.
	ErrEmptyWeights = errors.New("weights must not be empty")
	// ErrNonPositiveWeight indicates a weight less than or equal to zero.
	ErrNonPositiveWeight = errors.New("weights must all be positive")
	// ErrInvalidAllocation indicates a SplitAllocation violates domain invariants.
	ErrInvalidAllocation = errors.New("split allocation violates domain invariants")
)

// Validate checks that the FeeTier is one of the five supported constants.
func (t FeeTier) Validate() error {
	switch t {
	case TierRetail, TierPlus, TierPrime, TierSovereign, TierInternal:
		return nil
	default:
		return ErrUnknownFeeTier
	}
}

// SplitAllocation holds the exact int64 fee, net amount, and per-weight cent shares.
type SplitAllocation struct {
	FeeCents    int64   `json:"fee_cents"`
	NetCents    int64   `json:"net_cents"`
	SharesCents []int64 `json:"shares_cents"`
}

// Validate checks that the allocation fields are non-negative and shares sum to NetCents.
func (r SplitAllocation) Validate() error {
	if r.FeeCents < 0 || r.NetCents < 0 || len(r.SharesCents) == 0 {
		return ErrInvalidAllocation
	}
	var sum int64
	for i := range r.SharesCents {
		share := r.SharesCents[i]
		if share < 0 {
			return ErrInvalidAllocation
		}
		sum += share
	}
	if sum != r.NetCents {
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
	for i := range weights {
		w := weights[i]
		if w <= 0 {
			return 0, ErrNonPositiveWeight
		}
		total += w
	}
	return total, nil
}

// AllocateBpsSplit computes the exact int64 fee, net amount, and pro-rata cent shares.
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
	if totalWeight <= 0 {
		return SplitAllocation{}, ErrNonPositiveWeight
	}

	feeCents := (grossCents * bps) / bpsDivisor
	netCents := grossCents - feeCents
	shares := make([]int64, len(weights))
	var baseSum int64
	for i := range weights {
		base := (netCents * weights[i]) / totalWeight
		shares[i] = base
		baseSum += base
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
