use std::collections::HashSet;
use std::error::Error;

use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn fee_tier_bps_and_all_tiers_at_100_000() {
    assert_eq!(FeeTier::Retail.bps(), 35);
    assert_eq!(FeeTier::Plus.bps(), 20);
    assert_eq!(FeeTier::Prime.bps(), 10);
    assert_eq!(FeeTier::Sovereign.bps(), 3);
    assert_eq!(FeeTier::Internal.bps(), 0);

    let cases = [
        (FeeTier::Retail, 350, 99_650),
        (FeeTier::Plus, 200, 99_800),
        (FeeTier::Prime, 100, 99_900),
        (FeeTier::Sovereign, 30, 99_970),
        (FeeTier::Internal, 0, 100_000),
    ];

    for (tier, expected_fee, expected_net) in cases {
        let result = allocate_bps_split(100_000, tier, &[1]).expect("valid input");
        assert_eq!(result.fee_cents, expected_fee);
        assert_eq!(result.net_cents, expected_net);
        assert_eq!(result.shares_cents, vec![expected_net]);
    }
}

#[test]
fn fee_tier_derives_copy_eq_hash_debug() {
    let tier = FeeTier::Retail;
    let copied = tier;
    assert_eq!(tier, copied);
    assert!(!format!("{tier:?}").is_empty());

    let mut set = HashSet::new();
    set.insert(FeeTier::Retail);
    set.insert(FeeTier::Plus);
    set.insert(FeeTier::Retail);
    assert_eq!(set.len(), 2);
}

#[test]
fn retail_tier_pro_rata_with_remainder_distribution() {
    let alloc = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]).expect("valid split");
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        }
    );
    assert_eq!(
        alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(),
        10_000
    );
}

#[test]
fn unequal_weights_with_exact_division_zero_remainder() {
    let alloc = allocate_bps_split(10_000, FeeTier::Internal, &[1, 3, 6]).expect("valid split");
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 10_000,
            shares_cents: vec![1_000, 3_000, 6_000],
        }
    );
}

#[test]
fn zero_gross_amount_and_small_gross_truncating_fee() {
    let zero_alloc = allocate_bps_split(0, FeeTier::Retail, &[2, 5]).expect("valid zero gross");
    assert_eq!(
        zero_alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        }
    );

    let small_alloc = allocate_bps_split(5, FeeTier::Retail, &[1, 2, 3]).expect("valid small gross");
    assert_eq!(
        small_alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 5,
            shares_cents: vec![1, 2, 2],
        }
    );
    assert_eq!(
        small_alloc.fee_cents + small_alloc.shares_cents.iter().sum::<i128>(),
        5
    );
}

#[test]
fn single_recipient_allocation() {
    let alloc = allocate_bps_split(12_345, FeeTier::Prime, &[42]).expect("valid single recipient");
    assert_eq!(alloc.fee_cents, 12);
    assert_eq!(alloc.net_cents, 12_333);
    assert_eq!(alloc.shares_cents, vec![12_333]);
}

#[test]
fn rejects_invalid_inputs_with_precedence() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Plus, &[1, 1]),
        Err(SplitError::NegativeGrossCents { gross_cents: -1 })
    );
    assert_eq!(
        allocate_bps_split(-10, FeeTier::Plus, &[]),
        Err(SplitError::NegativeGrossCents { gross_cents: -10 })
    );
    assert_eq!(
        allocate_bps_split(-10, FeeTier::Plus, &[0]),
        Err(SplitError::NegativeGrossCents { gross_cents: -10 })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[5, 0, 3]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0
        })
    );
    assert_eq!(
        allocate_bps_split(0, FeeTier::Sovereign, &[5, -2, 3]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -2
        })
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

    for err in &errors {
        assert!(!err.to_string().is_empty());
        let dyn_err: &dyn Error = err;
        assert!(!dyn_err.to_string().is_empty());
    }
}

#[test]
fn handles_arithmetic_overflow_without_panicking() {
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Internal, &[2, 2]),
        Err(SplitError::ArithmeticOverflow)
    );
}

#[test]
fn cent_conservation_property_matrix() {
    let gross_values = [0, 1, 2, 7, 99, 100, 1_000, 9_999, 123_456, 1_000_001];
    let tiers = [
        FeeTier::Retail,
        FeeTier::Plus,
        FeeTier::Prime,
        FeeTier::Sovereign,
        FeeTier::Internal,
    ];
    let weight_sets: &[&[i128]] = &[
        &[1],
        &[1, 1],
        &[1, 1, 1],
        &[1, 2, 3, 4],
        &[7, 13, 29, 51],
        &[100, 1, 1, 1, 1],
    ];

    for &gross in &gross_values {
        for &tier in &tiers {
            for &weights in weight_sets {
                let alloc = allocate_bps_split(gross, tier, weights).expect("matrix case succeeds");
                assert_eq!(alloc.shares_cents.len(), weights.len());
                let shares_sum: i128 = alloc.shares_cents.iter().sum();
                assert_eq!(shares_sum, alloc.net_cents);
                assert_eq!(alloc.fee_cents + shares_sum, gross);
            }
        }
    }
}
