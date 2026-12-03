use std::error::Error;

use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn all_fee_tiers_apply_exact_bps_rates() {
    let cases = [
        (FeeTier::Retail, 350, 99_650),
        (FeeTier::Plus, 200, 99_800),
        (FeeTier::Prime, 100, 99_900),
        (FeeTier::Sovereign, 30, 99_970),
        (FeeTier::Internal, 0, 100_000),
    ];

    for (tier, expected_fee, expected_net) in cases {
        let allocation = allocate_bps_split(100_000, tier, &[1])
            .expect("valid input should succeed");
        assert_eq!(
            allocation,
            SplitAllocation {
                fee_cents: expected_fee,
                net_cents: expected_net,
                shares_cents: vec![expected_net],
            }
        );
    }
}

#[test]
fn retail_tier_equal_weights_distributes_remainder_to_prefix() {
    let allocation = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1])
        .expect("valid input should succeed");

    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        }
    );
    assert_eq!(
        allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>(),
        10_000
    );
}

#[test]
fn unequal_weights_distributes_remainder_to_prefix() {
    let allocation = allocate_bps_split(1_000, FeeTier::Internal, &[1, 2, 4])
        .expect("valid input should succeed");

    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 1_000,
            shares_cents: vec![143, 286, 571],
        }
    );
    assert_eq!(
        allocation.fee_cents + allocation.shares_cents.iter().sum::<i128>(),
        1_000
    );
}

#[test]
fn zero_gross_cents_produces_zero_fee_and_shares() {
    let allocation = allocate_bps_split(0, FeeTier::Plus, &[5, 10])
        .expect("zero gross cents should succeed");

    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        }
    );
}

#[test]
fn small_gross_truncates_fee_to_zero() {
    let allocation = allocate_bps_split(100, FeeTier::Retail, &[1, 1])
        .expect("small gross cents should succeed");

    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 100,
            shares_cents: vec![50, 50],
        }
    );
}

#[test]
fn rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[1, 2]),
        Err(SplitError::NegativeGrossCents { gross_cents: -1 })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Retail, &[10, 0, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Retail, &[10, -3, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -3,
        })
    );
}

#[test]
fn returns_arithmetic_overflow_without_panicking() {
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Internal, &[2, 3]),
        Err(SplitError::ArithmeticOverflow)
    );
}

#[test]
fn split_error_implements_display_and_std_error() {
    let errors = [
        SplitError::NegativeGrossCents { gross_cents: -5 },
        SplitError::EmptyWeights,
        SplitError::NonPositiveWeight {
            index: 2,
            weight: 0,
        },
        SplitError::ArithmeticOverflow,
    ];

    for err in errors {
        let msg = err.to_string();
        assert!(!msg.is_empty());
        let std_err: &dyn Error = &err;
        assert!(std_err.source().is_none());
    }
}

#[test]
fn conservation_invariant_holds_across_varied_inputs() {
    let tiers = [
        FeeTier::Retail,
        FeeTier::Plus,
        FeeTier::Prime,
        FeeTier::Sovereign,
        FeeTier::Internal,
    ];
    let gross_amounts = [0, 1, 7, 99, 100, 1_234, 99_999, 10_000_000];
    let weight_sets: [&[i128]; 5] = [&[1], &[1, 1], &[1, 2, 3], &[3, 5, 7, 11], &[100, 1, 1, 1, 1]];

    for &gross in &gross_amounts {
        for &tier in &tiers {
            for &weights in &weight_sets {
                let allocation = allocate_bps_split(gross, tier, weights)
                    .expect("valid inputs must conserve cents");
                assert_eq!(allocation.shares_cents.len(), weights.len());
                let shares_sum: i128 = allocation.shares_cents.iter().sum();
                assert_eq!(shares_sum, allocation.net_cents);
                assert_eq!(allocation.fee_cents + shares_sum, gross);
            }
        }
    }
}
