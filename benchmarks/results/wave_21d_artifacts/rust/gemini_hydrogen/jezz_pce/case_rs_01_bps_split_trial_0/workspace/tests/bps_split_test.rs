use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn assert_split_conserves(gross: i128, tier: FeeTier, bps: i128, weights: &[i128]) {
    let total_weight: i128 = weights.iter().sum();
    let result = allocate_bps_split(gross, tier, weights);
    assert!(result.is_ok());
    let Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    }) = result
    else {
        return;
    };

    let expected_fee = (gross * bps) / 10_000;
    let expected_net = gross - expected_fee;
    assert_eq!(fee_cents, expected_fee);
    assert_eq!(net_cents, expected_net);
    assert_eq!(shares_cents.len(), weights.len());

    let base_shares: Vec<i128> = weights
        .iter()
        .map(|&w| (expected_net * w) / total_weight)
        .collect();
    let base_sum: i128 = base_shares.iter().sum();
    let rem = expected_net - base_sum;
    for (idx, &share) in shares_cents.iter().enumerate() {
        let bonus = if (idx as i128) < rem { 1 } else { 0 };
        assert_eq!(share, base_shares[idx] + bonus);
    }
    let total_shares: i128 = shares_cents.iter().sum();
    assert_eq!(total_shares, net_cents);
    assert_eq!(fee_cents + total_shares, gross);
}

#[test]
fn test_bps_split_conserves_cents() {
    let tiers = [
        (FeeTier::Retail, 35_i128),
        (FeeTier::Plus, 20_i128),
        (FeeTier::Prime, 10_i128),
        (FeeTier::Sovereign, 3_i128),
        (FeeTier::Internal, 0_i128),
    ];
    let weights = [3_i128, 5_i128, 7_i128, 11_i128];
    let gross_amounts = [0_i128, 1_i128, 10_000_i128, 100_001_i128, 999_999_i128];

    for &gross in &gross_amounts {
        for &(tier, bps) in &tiers {
            assert_split_conserves(gross, tier, bps, &weights);
        }
    }

    let equal_split = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]);
    assert_eq!(
        equal_split,
        Ok(SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        })
    );
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossCents(-1))
    );
    assert_eq!(
        allocate_bps_split(-10_000, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGrossCents(-10_000))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[10, 0, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, 5, -3]),
        Err(SplitError::NonPositiveWeight {
            index: 2,
            weight: -3,
        })
    );
}
