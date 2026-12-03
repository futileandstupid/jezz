use std::error::Error;

use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn retail_tier_equal_weights_remainder_distribution() {
    let alloc = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]).unwrap();
    assert_eq!(alloc.fee_cents, 35);
    assert_eq!(alloc.net_cents, 9_965);
    assert_eq!(alloc.shares_cents, vec![3_322, 3_322, 3_321]);
    assert_eq!(alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(), 10_000);
}

#[test]
fn internal_tier_zero_fee_uneven_weights() {
    let alloc = allocate_bps_split(100, FeeTier::Internal, &[1, 2, 3]).unwrap();
    assert_eq!(alloc.fee_cents, 0);
    assert_eq!(alloc.net_cents, 100);
    assert_eq!(alloc.shares_cents, vec![17, 33, 50]);
    assert_eq!(alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(), 100);
}

#[test]
fn all_five_fee_tiers_exact_bps() {
    let cases = [
        (FeeTier::Retail, 350_i128),
        (FeeTier::Plus, 200),
        (FeeTier::Prime, 100),
        (FeeTier::Sovereign, 30),
        (FeeTier::Internal, 0),
    ];

    for (tier, expected_fee) in cases {
        let alloc = allocate_bps_split(100_000, tier, &[1]).unwrap();
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, 100_000 - expected_fee);
        assert_eq!(alloc.shares_cents, vec![100_000 - expected_fee]);
    }
}

#[test]
fn zero_gross_amount_succeeds() {
    let alloc = allocate_bps_split(0, FeeTier::Prime, &[2, 5]).unwrap();
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        }
    );
}

#[test]
fn negative_gross_amount_rejected() {
    let err = allocate_bps_split(-1, FeeTier::Plus, &[1, 1]).unwrap_err();
    assert_eq!(err, SplitError::NegativeGrossAmount(-1));
}

#[test]
fn empty_weights_rejected() {
    let err = allocate_bps_split(1_000, FeeTier::Sovereign, &[]).unwrap_err();
    assert_eq!(err, SplitError::EmptyWeights);
}

#[test]
fn zero_and_negative_weights_rejected() {
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[3, 0, 2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[3, -5, 2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -5,
        })
    );
}

#[test]
fn arithmetic_overflow_paths_return_error() {
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(100, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[4, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
}

#[test]
fn split_error_implements_display_and_error() {
    let variants: Vec<SplitError> = vec![
        SplitError::NegativeGrossAmount(-42),
        SplitError::EmptyWeights,
        SplitError::NonPositiveWeight {
            index: 2,
            weight: 0,
        },
        SplitError::ArithmeticOverflow,
    ];

    for err in variants {
        let rendered = err.to_string();
        assert!(!rendered.is_empty());
        let dyn_err: &dyn Error = &err;
        assert!(dyn_err.source().is_none());
    }
}
