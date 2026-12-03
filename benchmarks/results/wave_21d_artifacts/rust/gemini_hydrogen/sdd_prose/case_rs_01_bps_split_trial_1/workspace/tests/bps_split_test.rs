use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

#[test]
fn retail_fee_split_with_remainder() {
    let res = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![4_983, 4_982],
        })
    );
    if let Ok(alloc) = res {
        assert_eq!(alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(), 10_000);
    }
}

#[test]
fn internal_tier_uneven_split_prefix_remainder() {
    let res = allocate_bps_split(10, FeeTier::Internal, &[1, 1, 1]);
    assert_eq!(
        res,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 10,
            shares_cents: vec![4, 3, 3],
        })
    );
    if let Ok(alloc) = res {
        assert_eq!(alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(), 10);
    }
}

#[test]
fn all_fee_tier_rates() {
    let expected = [
        (FeeTier::Retail, 350),
        (FeeTier::Plus, 200),
        (FeeTier::Prime, 100),
        (FeeTier::Sovereign, 30),
        (FeeTier::Internal, 0),
    ];

    for (tier, expected_fee) in expected {
        let alloc = allocate_bps_split(100_000, tier, &[1]).expect("valid input");
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, 100_000 - expected_fee);
        assert_eq!(alloc.shares_cents, vec![100_000 - expected_fee]);
    }
}

#[test]
fn zero_gross_cents_valid_weights() {
    let res = allocate_bps_split(0, FeeTier::Plus, &[2, 3]);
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
fn rejects_negative_gross_cents() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[1, 2]),
        Err(SplitError::NegativeGrossCents)
    );
}

#[test]
fn rejects_empty_weights() {
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[]),
        Err(SplitError::EmptyWeights)
    );
}

#[test]
fn rejects_non_positive_weights() {
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[5, 0, 3]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[5, -2]),
        Err(SplitError::NonPositiveWeight)
    );
}

#[test]
fn conservation_invariant_across_varied_inputs() {
    let cases: &[(i128, FeeTier, &[i128])] = &[
        (1, FeeTier::Retail, &[1, 2, 3, 4]),
        (999, FeeTier::Plus, &[7, 13, 29]),
        (123_456_789, FeeTier::Prime, &[10, 20, 30, 40, 50]),
        (50_003, FeeTier::Sovereign, &[3, 3, 3, 1]),
        (77, FeeTier::Internal, &[2, 5, 11, 13, 17]),
    ];

    for &(gross, tier, weights) in cases {
        let alloc = allocate_bps_split(gross, tier, weights).expect("valid case");
        assert_eq!(alloc.shares_cents.len(), weights.len());
        let shares_sum: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(shares_sum, alloc.net_cents);
        assert_eq!(alloc.fee_cents + shares_sum, gross);
    }
}
