use std::error::Error;

use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

fn assert_conserved(gross_cents: i128, weights: &[i128], allocation: &SplitAllocation) {
    assert_eq!(allocation.shares_cents.len(), weights.len());
    let shares_sum: i128 = allocation.shares_cents.iter().sum();
    assert_eq!(shares_sum, allocation.net_cents);
    assert_eq!(allocation.fee_cents + shares_sum, gross_cents);
}

#[test]
fn retail_tier_even_split_no_remainder() {
    let weights = [1, 1];
    let allocation = allocate_bps_split(100_000, FeeTier::Retail, &weights)
        .expect("valid retail split should succeed");
    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 350,
            net_cents: 99_650,
            shares_cents: vec![49_825, 49_825],
        }
    );
    assert_conserved(100_000, &weights, &allocation);
}

#[test]
fn internal_tier_remainder_to_first_index() {
    let weights = [1, 1, 1];
    let allocation = allocate_bps_split(100, FeeTier::Internal, &weights)
        .expect("valid internal split should succeed");
    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 100,
            shares_cents: vec![34, 33, 33],
        }
    );
    assert_conserved(100, &weights, &allocation);
}

#[test]
fn plus_tier_multi_cent_remainder_prefix_distribution() {
    let weights = [1, 1, 1];
    let allocation = allocate_bps_split(10_000, FeeTier::Plus, &weights)
        .expect("valid plus split should succeed");
    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 20,
            net_cents: 9_980,
            shares_cents: vec![3_327, 3_327, 3_326],
        }
    );
    assert_conserved(10_000, &weights, &allocation);
}

#[test]
fn prime_and_sovereign_tier_rates() {
    let weights = [3, 7];
    let prime = allocate_bps_split(1_000_000, FeeTier::Prime, &weights)
        .expect("valid prime split should succeed");
    assert_eq!(
        prime,
        SplitAllocation {
            fee_cents: 1_000,
            net_cents: 999_000,
            shares_cents: vec![299_700, 699_300],
        }
    );
    assert_conserved(1_000_000, &weights, &prime);

    let sovereign = allocate_bps_split(1_000_000, FeeTier::Sovereign, &weights)
        .expect("valid sovereign split should succeed");
    assert_eq!(
        sovereign,
        SplitAllocation {
            fee_cents: 300,
            net_cents: 999_700,
            shares_cents: vec![299_910, 699_790],
        }
    );
    assert_conserved(1_000_000, &weights, &sovereign);
}

#[test]
fn zero_gross_produces_zero_fee_and_shares() {
    let weights = [2, 5, 3];
    let allocation = allocate_bps_split(0, FeeTier::Retail, &weights)
        .expect("zero gross should succeed");
    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0, 0],
        }
    );
    assert_conserved(0, &weights, &allocation);
}

#[test]
fn single_recipient_receives_full_net_cents() {
    let weights = [42];
    let allocation = allocate_bps_split(12_345, FeeTier::Sovereign, &weights)
        .expect("single recipient should succeed");
    assert_eq!(allocation.fee_cents, 3);
    assert_eq!(allocation.net_cents, 12_342);
    assert_eq!(allocation.shares_cents, vec![12_342]);
    assert_conserved(12_345, &weights, &allocation);
}

#[test]
fn non_uniform_weights_with_multi_cent_remainder() {
    let weights = [2, 3, 4];
    let allocation = allocate_bps_split(100, FeeTier::Internal, &weights)
        .expect("non-uniform split should succeed");
    // base = [22, 33, 44], sum = 99, rem = 1 -> index 0 gets +1
    assert_eq!(allocation.shares_cents, vec![23, 33, 44]);
    assert_conserved(100, &weights, &allocation);

    let weights_multi = [3, 5, 7, 11];
    let multi = allocate_bps_split(101, FeeTier::Internal, &weights_multi)
        .expect("non-uniform multi-remainder split should succeed");
    // total = 26; bases: 11, 19, 27, 42 -> sum = 99, rem = 2 -> indices 0,1 get +1
    assert_eq!(multi.shares_cents, vec![12, 20, 27, 42]);
    assert_conserved(101, &weights_multi, &multi);
}

#[test]
fn rejects_negative_gross() {
    let err = allocate_bps_split(-1, FeeTier::Retail, &[1])
        .expect_err("negative gross should fail");
    assert_eq!(err, SplitError::NegativeGross { gross_cents: -1 });
}

#[test]
fn rejects_empty_weights() {
    let err = allocate_bps_split(1_000, FeeTier::Prime, &[])
        .expect_err("empty weights should fail");
    assert_eq!(err, SplitError::EmptyWeights);
}

#[test]
fn rejects_zero_or_negative_weights_with_first_index() {
    let err_zero = allocate_bps_split(1_000, FeeTier::Plus, &[5, 0, 2])
        .expect_err("zero weight should fail");
    assert_eq!(
        err_zero,
        SplitError::NonPositiveWeight {
            index: 1,
            weight: 0
        }
    );

    let err_neg = allocate_bps_split(1_000, FeeTier::Plus, &[5, -3])
        .expect_err("negative weight should fail");
    assert_eq!(
        err_neg,
        SplitError::NonPositiveWeight {
            index: 1,
            weight: -3
        }
    );
}

#[test]
fn rejects_arithmetic_overflow_across_stages() {
    let fee_overflow = allocate_bps_split(i128::MAX, FeeTier::Retail, &[1])
        .expect_err("fee multiplication overflow should fail");
    assert_eq!(fee_overflow, SplitError::ArithmeticOverflow);

    let weight_sum_overflow = allocate_bps_split(100, FeeTier::Internal, &[i128::MAX, 1])
        .expect_err("weight sum overflow should fail");
    assert_eq!(weight_sum_overflow, SplitError::ArithmeticOverflow);

    let share_mul_overflow = allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[3, 1])
        .expect_err("net_cents * weight overflow should fail");
    assert_eq!(share_mul_overflow, SplitError::ArithmeticOverflow);
}

#[test]
fn error_display_and_std_error_trait() {
    let cases: [(SplitError, &str); 4] = [
        (
            SplitError::NegativeGross { gross_cents: -5 },
            "gross_cents must be non-negative, got -5",
        ),
        (SplitError::EmptyWeights, "weights must not be empty"),
        (
            SplitError::NonPositiveWeight {
                index: 2,
                weight: 0,
            },
            "weight at index 2 must be positive, got 0",
        ),
        (
            SplitError::ArithmeticOverflow,
            "arithmetic overflow during split calculation",
        ),
    ];

    for (err, expected) in cases {
        assert_eq!(err.to_string(), expected);
        let dyn_err: &dyn Error = &err;
        assert_eq!(dyn_err.to_string(), expected);
        assert!(dyn_err.source().is_none());
    }
}
