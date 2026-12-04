use std::error::Error;

use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn standard_retail_fee_and_even_split() {
    let alloc = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1]).expect("valid split");
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![4_983, 4_982],
        }
    );
    assert_eq!(
        alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(),
        10_000
    );
}

#[test]
fn prefix_remainder_distribution_equal_and_unequal_weights() {
    let rem1 = allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1]).expect("valid split");
    assert_eq!(rem1.fee_cents, 0);
    assert_eq!(rem1.net_cents, 100);
    assert_eq!(rem1.shares_cents, vec![34, 33, 33]);

    let rem2 = allocate_bps_split(101, FeeTier::Internal, &[1, 1, 1]).expect("valid split");
    assert_eq!(rem2.fee_cents, 0);
    assert_eq!(rem2.net_cents, 101);
    assert_eq!(rem2.shares_cents, vec![34, 34, 33]);

    // Uneven weights: net = 10, weights = [1, 2, 3] (total = 6)
    // base = [1, 3, 5], base_sum = 9, rem = 1 -> prefix [0] gets +1 => [2, 3, 5]
    let uneven = allocate_bps_split(10, FeeTier::Internal, &[1, 2, 3]).expect("valid split");
    assert_eq!(uneven.shares_cents, vec![2, 3, 5]);

    // Uneven weights with rem = 2: net = 11, weights = [1, 2, 3] (total = 6)
    // base = [1, 3, 5], base_sum = 9, rem = 2 -> prefix [0, 1] get +1 => [2, 4, 5]
    let uneven_rem2 = allocate_bps_split(11, FeeTier::Internal, &[1, 2, 3]).expect("valid split");
    assert_eq!(uneven_rem2.shares_cents, vec![2, 4, 5]);
}

#[test]
fn all_five_fee_tiers_apply_exact_rates() {
    let expected = [
        (FeeTier::Retail, 35, 350),
        (FeeTier::Plus, 20, 200),
        (FeeTier::Prime, 10, 100),
        (FeeTier::Sovereign, 3, 30),
        (FeeTier::Internal, 0, 0),
    ];

    for (tier, expected_bps, expected_fee) in expected {
        assert_eq!(tier.bps(), expected_bps);
        let alloc = allocate_bps_split(100_000, tier, &[1]).expect("valid split");
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, 100_000 - expected_fee);
        assert_eq!(alloc.shares_cents, vec![alloc.net_cents]);
    }
}

#[test]
fn zero_gross_and_small_truncating_amounts() {
    let zero = allocate_bps_split(0, FeeTier::Prime, &[2, 3, 5]).expect("valid split");
    assert_eq!(
        zero,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0, 0],
        }
    );

    // 285 * 35 = 9_975 < 10_000 => fee_cents truncates to 0
    for gross in [1_i128, 10, 285] {
        let alloc = allocate_bps_split(gross, FeeTier::Retail, &[1, 1]).expect("valid split");
        assert_eq!(alloc.fee_cents, 0);
        assert_eq!(alloc.net_cents, gross);
        assert_eq!(alloc.shares_cents.iter().sum::<i128>(), gross);
    }
}

#[test]
fn input_validation_errors_and_precedence() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossAmount(-1))
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[5, 0, 3]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[5, -2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -2,
        })
    );

    // Precedence: NegativeGrossAmount takes priority over EmptyWeights and NonPositiveWeight
    assert_eq!(
        allocate_bps_split(-5, FeeTier::Retail, &[]),
        Err(SplitError::NegativeGrossAmount(-5))
    );
    assert_eq!(
        allocate_bps_split(-5, FeeTier::Retail, &[0]),
        Err(SplitError::NegativeGrossAmount(-5))
    );
}

#[test]
fn arithmetic_overflow_protection() {
    // Fee multiplication overflow: i128::MAX * 35
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );

    // Weight summation overflow: i128::MAX + 1
    assert_eq!(
        allocate_bps_split(100, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );

    // Share numerator multiplication overflow: (i128::MAX / 2) * 3
    assert_eq!(
        allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[3, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
}

#[test]
fn split_error_implements_display_and_error() {
    let errors = [
        SplitError::NegativeGrossAmount(-42),
        SplitError::EmptyWeights,
        SplitError::NonPositiveWeight {
            index: 2,
            weight: -7,
        },
        SplitError::ArithmeticOverflow,
    ];

    for err in &errors {
        let msg = err.to_string();
        assert!(!msg.is_empty());
        let dyn_err: &dyn Error = err;
        assert!(dyn_err.source().is_none());
    }
}

#[test]
fn conservation_invariant_sweep() {
    let amounts = [0_i128, 1, 7, 99, 100, 101, 9_999, 10_000, 123_456, 1_000_003];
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

    for &gross in &amounts {
        for &tier in &tiers {
            for &weights in weight_sets {
                let alloc = allocate_bps_split(gross, tier, weights).expect("valid split");
                assert_eq!(alloc.shares_cents.len(), weights.len());
                let shares_sum: i128 = alloc.shares_cents.iter().sum();
                assert_eq!(shares_sum, alloc.net_cents);
                assert_eq!(alloc.fee_cents + shares_sum, gross);
                assert!(alloc.shares_cents.iter().all(|&s| s >= 0));
            }
        }
    }
}
