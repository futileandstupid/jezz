use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn verify_allocation(gross: i128, tier: FeeTier, bps: i128, weights: &[i128]) {
    let res = allocate_bps_split(gross, tier, weights);
    assert!(res.is_ok());
    if let Ok(alloc) = res {
        let expected_fee = (gross * bps) / 10_000;
        let expected_net = gross - expected_fee;
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, expected_net);
        assert_eq!(alloc.shares_cents.len(), weights.len());

        let weight_sum: i128 = weights.iter().sum();
        let mut base_sum = 0_i128;
        let mut base_shares = Vec::with_capacity(weights.len());
        for &w in weights {
            let base = (expected_net * w) / weight_sum;
            base_sum += base;
            base_shares.push(base);
        }
        let rem = expected_net - base_sum;
        for (idx, share) in alloc.shares_cents.iter().enumerate() {
            let extra = if (idx as i128) < rem { 1 } else { 0 };
            assert_eq!(*share, base_shares[idx] + extra);
        }
        let shares_sum: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(alloc.fee_cents + shares_sum, gross);
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    let res1 = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]);
    assert_eq!(
        res1,
        Ok(SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        })
    );

    let res_zero = allocate_bps_split(0, FeeTier::Plus, &[2, 3, 5]);
    assert_eq!(
        res_zero,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0, 0],
        })
    );

    let tiers = [
        (FeeTier::Retail, 35_i128),
        (FeeTier::Plus, 20_i128),
        (FeeTier::Prime, 10_i128),
        (FeeTier::Sovereign, 3_i128),
        (FeeTier::Internal, 0_i128),
    ];
    let cases: &[(i128, &[i128])] = &[
        (1, &[1]),
        (17, &[1, 2, 3]),
        (100_000, &[10, 20, 30, 40]),
        (123_456_789, &[7, 11, 13, 17, 19]),
    ];

    for (tier, bps) in tiers {
        for &(gross, weights) in cases {
            verify_allocation(gross, tier, bps, weights);
        }
    }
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
        allocate_bps_split(10_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Prime, &[0]),
        Err(SplitError::NonPositiveWeight {
            index: 0,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[3, -5, 2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -5,
        })
    );
}
