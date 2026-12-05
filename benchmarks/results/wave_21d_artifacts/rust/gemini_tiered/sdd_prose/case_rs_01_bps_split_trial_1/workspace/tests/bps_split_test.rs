use std::error::Error;

use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

fn assert_conserved(gross_cents: i128, weights_len: usize, alloc: &SplitAllocation) {
    assert_eq!(alloc.shares_cents.len(), weights_len);
    assert!(alloc.fee_cents >= 0);
    assert!(alloc.net_cents >= 0);
    assert!(alloc.shares_cents.iter().all(|&s| s >= 0));
    let shares_sum: i128 = alloc.shares_cents.iter().sum();
    assert_eq!(shares_sum, alloc.net_cents);
    assert_eq!(alloc.fee_cents + shares_sum, gross_cents);
}

#[test]
fn retail_tier_and_equal_weight_split_with_remainder() {
    let alloc = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]).unwrap();
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        }
    );
    assert_conserved(10_000, 3, &alloc);
}

#[test]
fn all_five_fee_tier_rates() {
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
        let alloc = allocate_bps_split(100_000, tier, &[1]).unwrap();
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, expected_net);
        assert_eq!(alloc.shares_cents, vec![expected_net]);
        assert_conserved(100_000, 1, &alloc);
    }
}

#[test]
fn weighted_pro_rata_and_prefix_remainder_distribution() {
    let seven_equal = allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1, 1, 1, 1, 1]).unwrap();
    assert_eq!(seven_equal.fee_cents, 0);
    assert_eq!(seven_equal.net_cents, 100);
    assert_eq!(seven_equal.shares_cents, vec![15, 15, 14, 14, 14, 14, 14]);
    assert_conserved(100, 7, &seven_equal);

    let exact_weighted = allocate_bps_split(100, FeeTier::Internal, &[1, 2, 3, 4]).unwrap();
    assert_eq!(exact_weighted.shares_cents, vec![10, 20, 30, 40]);
    assert_conserved(100, 4, &exact_weighted);

    // Non-divisible weighted split: 103 across [1, 2, 3, 4] (total 10)
    // base shares: [10, 20, 30, 41] = 101, rem = 2 -> prefix +1 to indices 0, 1
    let non_divisible = allocate_bps_split(103, FeeTier::Internal, &[1, 2, 3, 4]).unwrap();
    assert_eq!(non_divisible.shares_cents, vec![11, 21, 30, 41]);
    assert_conserved(103, 4, &non_divisible);
}

#[test]
fn zero_and_small_gross_amounts() {
    let zero_alloc = allocate_bps_split(0, FeeTier::Retail, &[2, 3]).unwrap();
    assert_eq!(
        zero_alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        }
    );
    assert_conserved(0, 2, &zero_alloc);

    let small_alloc = allocate_bps_split(50, FeeTier::Plus, &[1, 2]).unwrap();
    assert_eq!(
        small_alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 50,
            shares_cents: vec![17, 33],
        }
    );
    assert_conserved(50, 2, &small_alloc);
}

#[test]
fn rejects_invalid_inputs_with_expected_precedence() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[1, 1]),
        Err(SplitError::NegativeGrossAmount { gross_cents: -1 })
    );
    assert_eq!(
        allocate_bps_split(i128::MIN, FeeTier::Internal, &[]),
        Err(SplitError::NegativeGrossAmount {
            gross_cents: i128::MIN
        })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[5, 0, 3]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0
        })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[5, -2, 3]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -2
        })
    );
}

#[test]
fn overflow_protection_on_extreme_inputs() {
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1, 1]),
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
fn split_error_display_and_error_trait_conformance() {
    let variants: [SplitError; 4] = [
        SplitError::NegativeGrossAmount { gross_cents: -5 },
        SplitError::EmptyWeights,
        SplitError::NonPositiveWeight {
            index: 2,
            weight: 0,
        },
        SplitError::ArithmeticOverflow,
    ];

    for err in variants {
        let msg = err.to_string();
        assert!(!msg.is_empty());
        let dyn_err: &dyn Error = &err;
        assert!(dyn_err.source().is_none());
    }
}
