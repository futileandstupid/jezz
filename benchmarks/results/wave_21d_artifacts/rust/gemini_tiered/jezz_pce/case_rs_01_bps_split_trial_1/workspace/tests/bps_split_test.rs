use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn expected_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn assert_split_case(gross: i128, tier: FeeTier, weights: &[i128]) {
    let bps = expected_bps(tier);
    let expected_fee = (gross * bps) / 10_000;
    let expected_net = gross - expected_fee;
    let weight_sum: i128 = weights.iter().sum();
    let mut expected_shares: Vec<i128> = weights
        .iter()
        .map(|&w| (expected_net * w) / weight_sum)
        .collect();
    let base_sum: i128 = expected_shares.iter().sum();
    let rem = expected_net - base_sum;
    for (idx, share) in expected_shares.iter_mut().enumerate() {
        if (idx as i128) < rem {
            *share += 1;
        }
    }
    let result = allocate_bps_split(gross, tier, weights);
    assert_eq!(
        result,
        Ok(SplitAllocation {
            fee_cents: expected_fee,
            net_cents: expected_net,
            shares_cents: expected_shares.clone(),
        })
    );
    let shares_sum: i128 = expected_shares.iter().sum();
    assert_eq!(expected_fee + shares_sum, gross);
}

#[test]
fn test_bps_split_conserves_cents() {
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]),
        Ok(SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![3_322, 3_322, 3_321],
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Plus, &[1, 2, 3]),
        Ok(SplitAllocation {
            fee_cents: 20,
            net_cents: 9_980,
            shares_cents: vec![1_664, 3_326, 4_990],
        })
    );
    assert_eq!(
        allocate_bps_split(1_005, FeeTier::Prime, &[3, 7]),
        Ok(SplitAllocation {
            fee_cents: 1,
            net_cents: 1_004,
            shares_cents: vec![302, 702],
        })
    );
    assert_eq!(
        allocate_bps_split(100_000, FeeTier::Sovereign, &[1, 1, 1, 1]),
        Ok(SplitAllocation {
            fee_cents: 30,
            net_cents: 99_970,
            shares_cents: vec![24_993, 24_993, 24_992, 24_992],
        })
    );
    assert_eq!(
        allocate_bps_split(0, FeeTier::Internal, &[5, 10]),
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        })
    );

    let tiers = [
        FeeTier::Retail,
        FeeTier::Plus,
        FeeTier::Prime,
        FeeTier::Sovereign,
        FeeTier::Internal,
    ];
    let amounts = [0_i128, 1, 99, 10_007, 1_000_003];
    let weight_sets: [&[i128]; 3] = [&[1], &[1, 1, 1], &[2, 3, 5, 7]];

    for &tier in &tiers {
        for &gross in &amounts {
            for &weights in &weight_sets {
                assert_split_case(gross, tier, weights);
            }
        }
    }
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossAmount(-1))
    );
    assert_eq!(
        allocate_bps_split(-50_000, FeeTier::Internal, &[5]),
        Err(SplitError::NegativeGrossAmount(-50_000))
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
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, -3]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -3,
        })
    );
}
