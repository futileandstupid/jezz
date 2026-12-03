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
    let weights = [3_i128, 5, 2, 7];
    let weight_sum: i128 = weights.iter().sum();

    for &(tier, bps) in &tiers {
        for &gross in &[0_i128, 1, 99, 1_000, 10_000, 123_456_789] {
            let alloc: SplitAllocation = allocate_bps_split(gross, tier, &weights)
                .expect("valid positive weights and non-negative gross_cents should succeed");
            let expected_fee = (gross * bps) / 10_000;
            let expected_net = gross - expected_fee;
            assert_eq!(alloc.fee_cents, expected_fee);
            assert_eq!(alloc.net_cents, expected_net);
            assert_eq!(alloc.shares_cents.len(), weights.len());

            let mut base_sum = 0_i128;
            let mut bases = Vec::with_capacity(weights.len());
            for &w in &weights {
                let base = (expected_net * w) / weight_sum;
                base_sum += base;
                bases.push(base);
            }
            let rem = expected_net - base_sum;
            for (idx, (&actual, &base)) in alloc.shares_cents.iter().zip(bases.iter()).enumerate() {
                let expected_share = if (idx as i128) < rem { base + 1 } else { base };
                assert_eq!(actual, expected_share);
            }

            let shares_sum: i128 = alloc.shares_cents.iter().sum();
            assert_eq!(shares_sum, alloc.net_cents);
            assert_eq!(alloc.fee_cents + shares_sum, gross);
        }
    }

    let equal_three = allocate_bps_split(10_000, FeeTier::Internal, &[1, 1, 1])
        .expect("equal split should succeed");
    assert_eq!(equal_three.fee_cents, 0);
    assert_eq!(equal_three.net_cents, 10_000);
    assert_eq!(equal_three.shares_cents, vec![3334, 3333, 3333]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossCents(-1))
    );
    assert_eq!(
        allocate_bps_split(-10_000, FeeTier::Internal, &[5]),
        Err(SplitError::NegativeGrossCents(-10_000))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[0]),
        Err(SplitError::NonPositiveWeight { index: 0, weight: 0 })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, -5, 20]),
        Err(SplitError::NonPositiveWeight { index: 1, weight: -5 })
    );
}
