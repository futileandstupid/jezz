use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn check_conservation(gross_cents: i128, tier: FeeTier, weights: &[i128], expected_shares: &[i128]) {
    let result = allocate_bps_split(gross_cents, tier, weights);
    assert!(result.is_ok(), "expected Ok allocation, got {result:?}");
    if let Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    }) = result
    {
        let expected_fee = (gross_cents * tier.bps()) / 10_000;
        let expected_net = gross_cents - expected_fee;
        assert_eq!(fee_cents, expected_fee);
        assert_eq!(net_cents, expected_net);
        assert_eq!(shares_cents.as_slice(), expected_shares);
        let shares_sum: i128 = shares_cents.iter().sum();
        assert_eq!(shares_sum, net_cents);
        assert_eq!(fee_cents + shares_sum, gross_cents);
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    check_conservation(10_000, FeeTier::Retail, &[1, 1, 1], &[3322, 3322, 3321]);
    check_conservation(10_000, FeeTier::Plus, &[2, 3, 5], &[1996, 2994, 4990]);
    check_conservation(10_005, FeeTier::Prime, &[1, 2, 1], &[2499, 4998, 2498]);
    check_conservation(100_000, FeeTier::Sovereign, &[3, 1], &[74978, 24992]);
    check_conservation(7, FeeTier::Internal, &[1, 1, 1, 1], &[2, 2, 2, 1]);
    check_conservation(0, FeeTier::Retail, &[5, 10], &[0, 0]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossCents(-1))
    );
    assert_eq!(
        allocate_bps_split(-50_000, FeeTier::Internal, &[10]),
        Err(SplitError::NegativeGrossCents(-50_000))
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Prime, &[0, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 0,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[10, -3, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -3,
        })
    );
}
