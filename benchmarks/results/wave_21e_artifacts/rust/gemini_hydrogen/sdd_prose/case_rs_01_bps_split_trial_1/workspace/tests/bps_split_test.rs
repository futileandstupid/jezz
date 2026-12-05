use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

fn assert_invariants(gross_cents: i128, weights: &[i128], alloc: &SplitAllocation) {
    assert_eq!(alloc.shares_cents.len(), weights.len());
    assert_eq!(alloc.fee_cents + alloc.net_cents, gross_cents);
    let shares_sum: i128 = alloc.shares_cents.iter().sum();
    assert_eq!(shares_sum, alloc.net_cents);
    assert_eq!(alloc.fee_cents + shares_sum, gross_cents);
}

#[test]
fn retail_tier_even_split_with_remainder() {
    let gross = 10_000;
    let weights = [1, 1, 1];
    let alloc = allocate_bps_split(gross, FeeTier::Retail, &weights).unwrap();
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        }
    );
    assert_invariants(gross, &weights, &alloc);
}

#[test]
fn internal_tier_zero_fee_weighted_split() {
    let gross = 1_000;
    let weights = [1, 2, 3];
    let alloc = allocate_bps_split(gross, FeeTier::Internal, &weights).unwrap();
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 1_000,
            shares_cents: vec![167, 333, 500],
        }
    );
    assert_invariants(gross, &weights, &alloc);
}

#[test]
fn zero_gross_amount() {
    let gross = 0;
    let weights = [5, 10];
    let alloc = allocate_bps_split(gross, FeeTier::Prime, &weights).unwrap();
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        }
    );
    assert_invariants(gross, &weights, &alloc);
}

#[test]
fn all_fee_tiers_exact_integer_truncation() {
    let gross = 999;
    let weights = [1];
    let cases = [
        (FeeTier::Retail, 3),
        (FeeTier::Plus, 1),
        (FeeTier::Prime, 0),
        (FeeTier::Sovereign, 0),
        (FeeTier::Internal, 0),
    ];

    for (tier, expected_fee) in cases {
        let alloc = allocate_bps_split(gross, tier, &weights).unwrap();
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, gross - expected_fee);
        assert_eq!(alloc.shares_cents, vec![gross - expected_fee]);
        assert_invariants(gross, &weights, &alloc);
    }
}

#[test]
fn validation_errors() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Plus, &[1]),
        Err(SplitError::NegativeGross)
    );
    assert_eq!(
        allocate_bps_split(i128::MIN, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGross)
    );

    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[]),
        Err(SplitError::EmptyWeights)
    );

    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[2, 0]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[2, -3]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[i128::MAX, 1, -1]),
        Err(SplitError::NonPositiveWeight)
    );
}

#[test]
fn overflow_handling() {
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::Overflow)
    );

    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::Overflow)
    );

    assert_eq!(
        allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[3, 1]),
        Err(SplitError::Overflow)
    );
}
