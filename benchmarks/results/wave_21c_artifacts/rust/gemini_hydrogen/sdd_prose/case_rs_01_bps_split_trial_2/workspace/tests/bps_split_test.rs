use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn acceptance_retail_remainder_distribution() {
    let res = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        })
    );
}

#[test]
fn acceptance_internal_zero_fee_weighted_split() {
    let res = allocate_bps_split(1_000, FeeTier::Internal, &[1, 3]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 1_000,
            shares_cents: vec![250, 750],
        })
    );
}

#[test]
fn acceptance_zero_gross_cents() {
    let res = allocate_bps_split(0, FeeTier::Prime, &[2, 5]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        })
    );
}

#[test]
fn error_negative_gross() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Plus, &[1]),
        Err(SplitError::NegativeGross)
    );
}

#[test]
fn error_empty_weights() {
    assert_eq!(
        allocate_bps_split(500, FeeTier::Sovereign, &[]),
        Err(SplitError::EmptyWeights)
    );
}

#[test]
fn error_non_positive_weights() {
    assert_eq!(
        allocate_bps_split(500, FeeTier::Sovereign, &[10, 0]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(500, FeeTier::Sovereign, &[10, -5]),
        Err(SplitError::NonPositiveWeight)
    );
}

#[test]
fn all_fee_tiers_and_single_weight() {
    let cases = [
        (FeeTier::Retail, 35),
        (FeeTier::Plus, 20),
        (FeeTier::Prime, 10),
        (FeeTier::Sovereign, 3),
        (FeeTier::Internal, 0),
    ];

    for (tier, expected_fee) in cases {
        let alloc = allocate_bps_split(10_000, tier, &[42]).expect("valid single-weight split");
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, 10_000 - expected_fee);
        assert_eq!(alloc.shares_cents, vec![10_000 - expected_fee]);
    }
}

#[test]
fn overflow_boundaries() {
    // Overflow during gross_cents * bps
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );

    // Overflow during total_weight summation
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );

    // Overflow during net_cents * w
    assert_eq!(
        allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[3, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
}

#[test]
fn strict_cent_conservation_across_cases() {
    let gross_values = [0, 1, 7, 99, 1_234, 99_999, 1_000_003];
    let tiers = [
        FeeTier::Retail,
        FeeTier::Plus,
        FeeTier::Prime,
        FeeTier::Sovereign,
        FeeTier::Internal,
    ];
    let weight_sets: [&[i128]; 4] = [&[1], &[1, 1, 1], &[1, 2, 3, 5], &[10, 20, 30, 40, 50]];

    for &gross in &gross_values {
        for &tier in &tiers {
            for &weights in &weight_sets {
                let alloc = allocate_bps_split(gross, tier, weights).expect("valid conservation case");
                assert_eq!(alloc.shares_cents.len(), weights.len());
                assert_eq!(alloc.fee_cents + alloc.net_cents, gross);
                assert_eq!(alloc.shares_cents.iter().sum::<i128>(), alloc.net_cents);
            }
        }
    }
}
