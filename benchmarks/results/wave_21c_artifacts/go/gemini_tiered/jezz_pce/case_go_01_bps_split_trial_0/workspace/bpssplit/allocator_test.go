package bpssplit

import "testing"

func sumInt64(vals []int64) int64 {
	var total int64
	for _, v := range vals {
		total += v
	}
	return total
}

func TestBpsSplitConservesCents(t *testing.T) {
	tiers := []struct {
		tier FeeTier
		bps  int64
	}{
		{TierRetail, 35},
		{TierPlus, 20},
		{TierPrime, 10},
		{TierSovereign, 3},
		{TierInternal, 0},
	}
	cases := []struct {
		gross   int64
		weights []int64
	}{
		{0, []int64{1}},
		{1, []int64{1, 1, 1}},
		{10000, []int64{1, 2, 3}},
		{99999, []int64{7, 13, 19, 23}},
		{1234567, []int64{10, 20, 30, 40}},
	}
	for _, tc := range tiers {
		for _, c := range cases {
			alloc, err := AllocateBpsSplit(c.gross, tc.tier, c.weights)
			if err != nil {
				t.Fatalf("unexpected error for tier %q gross %d: %v", tc.tier, c.gross, err)
			}
			verifyAllocation(t, c.gross, tc.bps, c.weights, alloc)
		}
	}
}

func verifyAllocation(t *testing.T, gross int64, bps int64, weights []int64, alloc SplitAllocation) {
	t.Helper()
	wantFee := (gross * bps) / 10000
	if alloc.FeeCents != wantFee {
		t.Fatalf("FeeCents = %d, want %d", alloc.FeeCents, wantFee)
	}
	wantNet := gross - wantFee
	if alloc.NetCents != wantNet {
		t.Fatalf("NetCents = %d, want %d", alloc.NetCents, wantNet)
	}
	if len(alloc.SharesCents) != len(weights) {
		t.Fatalf("len(SharesCents) = %d, want %d", len(alloc.SharesCents), len(weights))
	}
	totalWeight := sumInt64(weights)
	var baseSum int64
	for _, w := range weights {
		baseSum += (wantNet * w) / totalWeight
	}
	rem := wantNet - baseSum
	for i, w := range weights {
		wantShare := (wantNet * w) / totalWeight
		if int64(i) < rem {
			wantShare++
		}
		if alloc.SharesCents[i] != wantShare {
			t.Fatalf("SharesCents[%d] = %d, want %d", i, alloc.SharesCents[i], wantShare)
		}
	}
	if alloc.FeeCents+sumInt64(alloc.SharesCents) != gross {
		t.Fatalf("conservation failed: %d + %d != %d", alloc.FeeCents, sumInt64(alloc.SharesCents), gross)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	invalidCases := []struct {
		name    string
		gross   int64
		tier    FeeTier
		weights []int64
	}{
		{"negative gross", -1, TierRetail, []int64{1}},
		{"large negative gross", -10000, TierInternal, []int64{2, 3}},
		{"unknown tier", 1000, FeeTier("vip"), []int64{1}},
		{"empty tier", 1000, FeeTier(""), []int64{1}},
		{"nil weights", 1000, TierPlus, nil},
		{"empty weights", 1000, TierPrime, []int64{}},
		{"zero weight", 1000, TierSovereign, []int64{1, 0, 2}},
		{"negative weight", 1000, TierRetail, []int64{3, -1}},
	}
	for _, tc := range invalidCases {
		alloc, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights)
		if err == nil {
			t.Fatalf("case %q: expected error, got nil (alloc=%+v)", tc.name, alloc)
		}
	}
}
