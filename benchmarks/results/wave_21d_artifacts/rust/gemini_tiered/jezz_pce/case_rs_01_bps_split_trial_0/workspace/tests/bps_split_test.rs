use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn check_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
    expected_fee: i128,
    expected_shares: &[i128],
) {
    let expected = SplitAllocation {
        fee_cents: expected_fee,
        net_cents: gross_cents - expected_fee,
        shares_cents: expected_shares.to_vec(),
    };
    let result = allocate_bps_split(gross_cents, tier, weights);
    assert_eq!(result, Ok(expected));
    if let Ok(alloc) = result {
        let shares_sum: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(alloc.fee_cents + shares_sum, gross_cents);
        assert_eq!(alloc.net_cents, shares_sum);
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    check_split(0, FeeTier::Retail, &[1, 2, 3], 0, &[0, 0, 0]);
    check_split(10_000, FeeTier::Retail, &[1, 1, 1], 35, &[3322, 3322, 3321]);
    check_split(10_000, FeeTier::Plus, &[2, 3, 5], 20, &[1996, 2994, 4990]);
    check_split(10_000, FeeTier::Prime, &[1, 2, 4], 10, &[1428, 2854, 5708]);
    check_split(10_000, FeeTier::Sovereign, &[3, 3, 4], 3, &[3000, 2999, 3998]);
    check_split(101, FeeTier::Internal, &[1, 2, 3], 0, &[17, 34, 50]);
    check_split(1, FeeTier::Retail, &[1, 1, 1], 0, &[1, 0, 0]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossAmount(-1))
    );
    assert_eq!(
        allocate_bps_split(i128::MIN, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGrossAmount(i128::MIN))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[0, 5]),
        Err(SplitError::NonPositiveWeight { index: 0, weight: 0 })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, -3, 5]),
        Err(SplitError::NonPositiveWeight { index: 1, weight: -3 })
    );
}
