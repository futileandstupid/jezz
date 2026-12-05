use bps_split_rs::{allocate_bps_split, FeeTier, SplitError};

fn expected_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn assert_split_invariants(gross_cents: i128, tier: FeeTier, weights: &[i128]) {
    let res = allocate_bps_split(gross_cents, tier, weights);
    assert!(res.is_ok());
    if let Ok(alloc) = res {
        let bps = expected_bps(tier);
        let expected_fee = (gross_cents * bps) / 10_000;
        let expected_net = gross_cents - expected_fee;
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, expected_net);
        assert_eq!(alloc.shares_cents.len(), weights.len());

        let total_weight: i128 = weights.iter().sum();
        let mut base_sum: i128 = 0;
        let mut bases = Vec::with_capacity(weights.len());
        for &w in weights {
            let base = (expected_net * w) / total_weight;
            bases.push(base);
            base_sum += base;
        }
        let rem = expected_net - base_sum;
        for (idx, (&actual, &base)) in alloc.shares_cents.iter().zip(bases.iter()).enumerate() {
            let expected_share = if (idx as i128) < rem { base + 1 } else { base };
            assert_eq!(actual, expected_share);
        }
        let shares_sum: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(alloc.fee_cents + shares_sum, gross_cents);
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    let tiers = [
        FeeTier::Retail,
        FeeTier::Plus,
        FeeTier::Prime,
        FeeTier::Sovereign,
        FeeTier::Internal,
    ];
    let cases: &[(i128, &[i128])] = &[
        (0, &[1]),
        (0, &[3, 7, 11]),
        (1, &[1, 1, 1]),
        (99, &[1, 2, 3]),
        (10_000, &[1, 1, 1]),
        (100_003, &[2, 3, 5, 7]),
        (1_234_567, &[10, 20, 30, 40]),
        (999_999_999_999, &[13, 29, 47]),
    ];
    for &tier in &tiers {
        for &(gross_cents, weights) in cases {
            assert_split_invariants(gross_cents, tier, weights);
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
        allocate_bps_split(10_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Prime, &[0]),
        Err(SplitError::NonPositiveWeight { index: 0, weight: 0 })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[10, -3, 5]),
        Err(SplitError::NonPositiveWeight { index: 1, weight: -3 })
    );
    assert_eq!(
        allocate_bps_split(0, FeeTier::Retail, &[4, 0]),
        Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })
    );
}
