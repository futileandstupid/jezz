use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn retail_tier_with_prefix_remainder_distribution() {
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
fn internal_tier_applies_zero_fee() {
    let res = allocate_bps_split(1_000, FeeTier::Internal, &[3, 7]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 1_000,
            shares_cents: vec![300, 700],
        })
    );
}

#[test]
fn zero_gross_amount_is_accepted() {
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
fn plus_and_sovereign_tiers_compute_truncated_fees() {
    let plus = allocate_bps_split(1_234, FeeTier::Plus, &[1]);
    assert_eq!(
        plus,
        Ok(SplitAllocation {
            fee_cents: 2,
            net_cents: 1_232,
            shares_cents: vec![1_232],
        })
    );

    let sovereign = allocate_bps_split(1_234, FeeTier::Sovereign, &[1]);
    assert_eq!(
        sovereign,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 1_234,
            shares_cents: vec![1_234],
        })
    );
}

#[test]
fn negative_gross_amount_is_rejected() {
    let res = allocate_bps_split(-1, FeeTier::Retail, &[1, 2]);
    assert_eq!(res, Err(SplitError::NegativeGrossAmount));
}

#[test]
fn empty_weights_slice_is_rejected() {
    let res = allocate_bps_split(1_000, FeeTier::Plus, &[]);
    assert_eq!(res, Err(SplitError::EmptyWeights));
}

#[test]
fn non_positive_weight_is_rejected() {
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[5, 0]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[5, -3]),
        Err(SplitError::NonPositiveWeight)
    );
}

#[test]
fn overflow_boundaries_return_arithmetic_overflow() {
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[3, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
}

#[test]
fn strict_cent_conservation_and_length_invariant() {
    let tiers = [
        FeeTier::Retail,
        FeeTier::Plus,
        FeeTier::Prime,
        FeeTier::Sovereign,
        FeeTier::Internal,
    ];
    let amounts = [0, 1, 7, 99, 1_234, 10_000, 999_999, 123_456_789];
    let weight_sets: &[&[i128]] = &[&[1], &[1, 1, 1], &[2, 3, 5, 7], &[10, 20, 30, 40, 50]];

    for &tier in &tiers {
        for &gross in &amounts {
            for &weights in weight_sets {
                let alloc = allocate_bps_split(gross, tier, weights)
                    .expect("valid inputs should not fail");
                assert_eq!(alloc.shares_cents.len(), weights.len());
                let shares_sum: i128 = alloc.shares_cents.iter().sum();
                assert_eq!(shares_sum, alloc.net_cents);
                assert_eq!(alloc.fee_cents + shares_sum, gross);
            }
        }
    }
}
