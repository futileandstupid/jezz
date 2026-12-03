use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn standard_fee_deduction_and_pro_rata_with_remainder() {
    let alloc = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]).unwrap();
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
fn zero_fee_internal_tier_split() {
    let alloc = allocate_bps_split(1_005, FeeTier::Internal, &[2, 3]).unwrap();
    assert_eq!(
        alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 1_005,
            shares_cents: vec![402, 603],
        }
    );
    assert_eq!(
        alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(),
        1_005
    );

    let single = allocate_bps_split(777, FeeTier::Internal, &[5]).unwrap();
    assert_eq!(single.fee_cents, 0);
    assert_eq!(single.net_cents, 777);
    assert_eq!(single.shares_cents, vec![777]);
}

#[test]
fn all_fee_tiers_apply_exact_basis_points() {
    let expected = [
        (FeeTier::Retail, 350),
        (FeeTier::Plus, 200),
        (FeeTier::Prime, 100),
        (FeeTier::Sovereign, 30),
        (FeeTier::Internal, 0),
    ];

    for (tier, expected_fee) in expected {
        let alloc = allocate_bps_split(100_000, tier, &[1]).unwrap();
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, 100_000 - expected_fee);
        assert_eq!(alloc.shares_cents, vec![100_000 - expected_fee]);
    }
}

#[test]
fn zero_gross_amount_succeeds() {
    let alloc = allocate_bps_split(0, FeeTier::Plus, &[10, 20]).unwrap();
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
fn validation_errors_returned_explicitly() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[1, 2]),
        Err(SplitError::NegativeGrossAmount)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[5, 0]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[5, -2]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[i128::MAX, i128::MAX, -1]),
        Err(SplitError::NonPositiveWeight)
    );
}

#[test]
fn checked_arithmetic_prevents_panic_on_overflow() {
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX / 2, FeeTier::Internal, &[3, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
}

#[test]
fn conservation_invariant_across_odd_and_prime_inputs() {
    let cases: &[(i128, FeeTier, &[i128])] = &[
        (1, FeeTier::Retail, &[1, 1, 1]),
        (97, FeeTier::Plus, &[3, 5, 7, 11]),
        (1_009, FeeTier::Prime, &[1, 2, 3, 5, 8, 13]),
        (999_983, FeeTier::Sovereign, &[17, 19, 23, 29, 31]),
        (12_345_679, FeeTier::Internal, &[7, 7, 7, 7, 7, 7, 7]),
    ];

    for &(gross_cents, tier, weights) in cases {
        let alloc = allocate_bps_split(gross_cents, tier, weights).unwrap();
        assert_eq!(alloc.shares_cents.len(), weights.len());
        assert_eq!(alloc.fee_cents + alloc.net_cents, gross_cents);
        assert_eq!(alloc.shares_cents.iter().sum::<i128>(), alloc.net_cents);
        assert_eq!(
            alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(),
            gross_cents
        );
    }
}
