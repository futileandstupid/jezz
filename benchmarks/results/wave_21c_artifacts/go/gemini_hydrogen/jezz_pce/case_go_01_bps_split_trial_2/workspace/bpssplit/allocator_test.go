package bpssplit

import "testing"

type splitCase struct {
	name       string
	gross      int64
	tier       FeeTier
	bps        int64
	weights    []int64
	wantShares []int64
}

func assertSplitCase(t *testing.T, tc splitCase) {
	t.Helper()
	alloc, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights)
	if err != nil {
		t.Fatalf("%s: unexpected error: %v", tc.name, err)
	}
	wantFee := (tc.gross * tc.bps) / 10000
	if alloc.FeeCents != wantFee {
		t.Fatalf("%s: FeeCents=%d want=%d", tc.name, alloc.FeeCents, wantFee)
	}
	if alloc.NetCents != tc.gross-wantFee {
		t.Fatalf("%s: NetCents=%d want=%d", tc.name, alloc.NetCents, tc.gross-wantFee)
	}
	if len(alloc.SharesCents) != len(tc.wantShares) {
		t.Fatalf("%s: len(SharesCents)=%d want=%d", tc.name, len(alloc.SharesCents), len(tc.wantShares))
	}
	var sum int64
	for i, share := range alloc.SharesCents {
		if share != tc.wantShares[i] {
			t.Fatalf("%s: SharesCents[%d]=%d want=%d", tc.name, i, share, tc.wantShares[i])
		}
		sum += share
	}
	if alloc.FeeCents+sum != tc.gross {
		t.Fatalf("%s: FeeCents+sum=%d want=%d", tc.name, alloc.FeeCents+sum, tc.gross)
	}
}

func TestBpsSplitConservesCents(t *testing.T) {
	cases := []splitCase{
		{"retail_equal", 10000, TierRetail, 35, []int64{1, 1, 1}, []int64{3322, 3322, 3321}},
		{"plus_weighted", 10001, TierPlus, 20, []int64{2, 3, 5}, []int64{1997, 2994, 4990}},
		{"prime_exact", 100000, TierPrime, 10, []int64{1, 1, 1, 1}, []int64{24975, 24975, 24975, 24975}},
		{"sovereign_odd", 100000, TierSovereign, 3, []int64{1, 2, 2}, []int64{19994, 39988, 39988}},
		{"internal_zero_fee", 103, TierInternal, 0, []int64{1, 1, 1, 1}, []int64{26, 26, 26, 25}},
		{"zero_gross", 0, TierRetail, 35, []int64{3, 7}, []int64{0, 0}},
	}

	for _, tc := range cases {
		assertSplitCase(t, tc)
	}
}

func TestBpsSplitRejectsInvalidInputs(t *testing.T) {
	cases := []struct {
		name    string
		gross   int64
		tier    FeeTier
		weights []int64
	}{
		{"negative_gross", -1, TierRetail, []int64{1, 1}},
		{"unknown_tier", 1000, FeeTier("vip"), []int64{1, 1}},
		{"empty_tier", 1000, FeeTier(""), []int64{1}},
		{"empty_weights", 1000, TierPlus, []int64{}},
		{"nil_weights", 1000, TierPrime, nil},
		{"zero_weight", 1000, TierSovereign, []int64{1, 0, 2}},
		{"negative_weight", 1000, TierInternal, []int64{2, -3}},
	}

	for _, tc := range cases {
		if _, err := AllocateBpsSplit(tc.gross, tc.tier, tc.weights); err == nil {
			t.Fatalf("%s: expected error, got nil", tc.name)
		}
	}
}
