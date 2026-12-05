use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn assert_conservation(gross: i128, tier: FeeTier, bps: i128, weights: &[i128]) {
    let total_weight: i128 = weights.iter().sum();
    let res = allocate_bps_split(gross, tier, weights);
    assert!(res.is_ok());
    let Ok(alloc) = res else {
        return;
    };

    let expected_fee = (gross * bps) / 10_000;
    let expected_net = gross - expected_fee;
    assert_eq!(alloc.fee_cents, expected_fee);
    assert_eq!(alloc.net_cents, expected_net);
    assert_eq!(alloc.shares_cents.len(), weights.len());

    let bases: Vec<i128> = weights
        .iter()
        .map(|w| (expected_net * w) / total_weight)
        .collect();
    let rem = expected_net - bases.iter().sum::<i128>();
    for (idx, (&share, &base)) in alloc.shares_cents.iter().zip(bases.iter()).enumerate() {
        let extra = i128::from((idx as i128) < rem);
        assert_eq!(share, base + extra);
    }
    assert_eq!(
        alloc.fee_cents + alloc.shares_cents.iter().sum::<i128>(),
        gross
    );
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
        allocate_bps_split(10_005, FeeTier::Plus, &[2, 3]),
        Ok(SplitAllocation {
            fee_cents: 20,
            net_cents: 9_985,
            shares_cents: vec![3_994, 5_991],
        })
    );

    assert_eq!(
        allocate_bps_split(50_000, FeeTier::Prime, &[1, 2, 3]),
        Ok(SplitAllocation {
            fee_cents: 50,
            net_cents: 49_950,
            shares_cents: vec![8_325, 16_650, 24_975],
        })
    );

    assert_eq!(
        allocate_bps_split(1_000_000, FeeTier::Sovereign, &[10, 20, 70]),
        Ok(SplitAllocation {
            fee_cents: 300,
            net_cents: 999_700,
            shares_cents: vec![99_970, 199_940, 699_790],
        })
    );

    assert_eq!(
        allocate_bps_split(10, FeeTier::Internal, &[1, 1, 1, 1]),
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 10,
            shares_cents: vec![3, 3, 2, 2],
        })
    );

    assert_eq!(
        allocate_bps_split(0, FeeTier::Retail, &[1, 2, 3]),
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
    let weights = [3_i128, 5, 7, 11];

    for gross in [0_i128, 1, 99, 1_234, 987_654] {
        for (tier, bps) in tiers {
            assert_conservation(gross, tier, bps, &weights);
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
        allocate_bps_split(i128::MIN, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGrossCents(i128::MIN))
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Prime, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Plus, &[0]),
        Err(SplitError::NonPositiveWeight {
            index: 0,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[10, 0, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Retail, &[10, 5, -3]),
        Err(SplitError::NonPositiveWeight {
            index: 2,
            weight: -3,
        })
    );
}
