use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

#[test]
fn test_bps_split_conserves_cents() {
    let tiers = [
        (FeeTier::Retail, 35_i128),
        (FeeTier::Plus, 20_i128),
        (FeeTier::Prime, 10_i128),
        (FeeTier::Sovereign, 3_i128),
        (FeeTier::Internal, 0_i128),
    ];

    let weights = [3_i128, 2_i128, 5_i128];
    let total_weight: i128 = weights.iter().sum();

    for &(tier, bps) in &tiers {
        for &gross in &[0_i128, 1, 99, 10_000, 123_456, 9_999_999] {
            let alloc: SplitAllocation = allocate_bps_split(gross, tier, &weights)
                .expect("valid inputs must succeed");
            let expected_fee = (gross * bps) / 10_000;
            let expected_net = gross - expected_fee;
            assert_eq!(alloc.fee_cents, expected_fee);
            assert_eq!(alloc.net_cents, expected_net);
            assert_eq!(alloc.shares_cents.len(), weights.len());

            let base: Vec<i128> = weights
                .iter()
                .map(|&w| (expected_net * w) / total_weight)
                .collect();
            let base_sum: i128 = base.iter().sum();
            let rem = expected_net - base_sum;
            let expected_shares: Vec<i128> = base
                .iter()
                .enumerate()
                .map(|(i, &b)| if (i as i128) < rem { b + 1 } else { b })
                .collect();

            assert_eq!(alloc.shares_cents, expected_shares);
            let share_sum: i128 = alloc.shares_cents.iter().sum();
            assert_eq!(alloc.fee_cents + share_sum, gross);
        }
    }

    // Explicit prefix remainder check: net = 100, weights = [1, 1, 1] -> [34, 33, 33]
    let equal_alloc = allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1])
        .expect("internal tier equal split must succeed");
    assert_eq!(equal_alloc.fee_cents, 0);
    assert_eq!(equal_alloc.net_cents, 100);
    assert_eq!(equal_alloc.shares_cents, vec![34, 33, 33]);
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
        allocate_bps_split(10_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Prime, &[10, 0, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[10, -3]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -3,
        })
    );
    assert!(allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]).is_err());
}
