use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn exact_split_without_remainder() {
    let res = allocate_bps_split(10_000, FeeTier::Plus, &[1, 1]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 20,
            net_cents: 9_980,
            shares_cents: vec![4_990, 4_990],
        })
    );
}

#[test]
fn zero_gross_cents() {
    let res = allocate_bps_split(0, FeeTier::Retail, &[2, 3]);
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
fn pro_rata_split_with_single_cent_remainder() {
    let res = allocate_bps_split(1_000, FeeTier::Internal, &[1, 1, 1]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 1_000,
            shares_cents: vec![334, 333, 333],
        })
    );
}

#[test]
fn pro_rata_split_with_multi_cent_remainder() {
    let res_100 = allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1]);
    assert_eq!(
        res_100,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 100,
            shares_cents: vec![34, 33, 33],
        })
    );

    let res_101 = allocate_bps_split(101, FeeTier::Internal, &[1, 1, 1]);
    assert_eq!(
        res_101,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 101,
            shares_cents: vec![34, 34, 33],
        })
    );
}

#[test]
fn all_fee_tiers_apply_exact_bps_rates() {
    let cases = [
        (FeeTier::Retail, 35, 9_965),
        (FeeTier::Plus, 20, 9_980),
        (FeeTier::Prime, 10, 9_990),
        (FeeTier::Sovereign, 3, 9_997),
        (FeeTier::Internal, 0, 10_000),
    ];

    for (tier, expected_fee, expected_net) in cases {
        let res = allocate_bps_split(10_000, tier, &[1]);
        assert_eq!(
            res,
            Ok(SplitAllocation {
                fee_cents: expected_fee,
                net_cents: expected_net,
                shares_cents: vec![expected_net],
            })
        );
    }
}

#[test]
fn unequal_weights_and_cent_conservation_invariant() {
    let cases: &[(i128, FeeTier, &[i128])] = &[
        (1, FeeTier::Retail, &[1, 2, 3]),
        (99, FeeTier::Sovereign, &[7, 13, 29]),
        (123_456, FeeTier::Prime, &[10, 25, 40, 25]),
        (9_876_543, FeeTier::Plus, &[3, 5, 7, 11, 13]),
        (50_000, FeeTier::Internal, &[100, 1]),
    ];

    for &(gross, tier, weights) in cases {
        let alloc = allocate_bps_split(gross, tier, weights).expect("valid split");
        let shares_sum: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(shares_sum, alloc.net_cents);
        assert_eq!(alloc.fee_cents + shares_sum, gross);
        assert_eq!(alloc.shares_cents.len(), weights.len());
    }
}

#[test]
fn error_cases_rejected_cleanly() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[1, 2]),
        Err(SplitError::NegativeGross)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[5, 0]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[5, -2]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::Overflow)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::Overflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Internal, &[2, 3]),
        Err(SplitError::Overflow)
    );
}
