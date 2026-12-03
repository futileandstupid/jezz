use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn check_conserves_cents(gross_cents: i128, tier: FeeTier, bps: i128, weights: &[i128]) {
    let result = allocate_bps_split(gross_cents, tier, weights);
    assert!(result.is_ok(), "expected Ok for gross={gross_cents}, got {result:?}");
    if let Ok(SplitAllocation { fee_cents, net_cents, shares_cents }) = result {
        let expected_fee = (gross_cents * bps) / 10_000;
        let expected_net = gross_cents - expected_fee;
        assert_eq!(fee_cents, expected_fee);
        assert_eq!(net_cents, expected_net);
        assert_eq!(shares_cents.len(), weights.len());

        let total_weight: i128 = weights.iter().sum();
        let mut base_sum: i128 = 0;
        let mut base_shares = Vec::with_capacity(weights.len());
        for &w in weights {
            let base = (expected_net * w) / total_weight;
            base_sum += base;
            base_shares.push(base);
        }
        let rem = expected_net - base_sum;
        for (idx, (&actual, base)) in shares_cents.iter().zip(base_shares.iter()).enumerate() {
            let expected_share = if (idx as i128) < rem { base + 1 } else { *base };
            assert_eq!(actual, expected_share, "mismatch at index {idx}");
        }

        let shares_sum: i128 = shares_cents.iter().sum();
        assert_eq!(shares_sum, net_cents);
        assert_eq!(fee_cents + shares_sum, gross_cents);
    }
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
    let cases: &[(i128, &[i128])] = &[
        (0, &[1, 2, 3]),
        (1, &[1, 1]),
        (99, &[1, 1, 1]),
        (10_000, &[1, 1, 1]),
        (123_456, &[2, 3, 5, 7]),
        (1_000_000_007, &[11, 13, 17, 19, 23]),
    ];

    for &(tier, bps) in &tiers {
        for &(gross, weights) in cases {
            check_conserves_cents(gross, tier, bps, weights);
        }
    }

    let exact = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]);
    assert_eq!(
        exact,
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
        Err(SplitError::NegativeGrossAmount(-1))
    );
    assert_eq!(
        allocate_bps_split(-50_000, FeeTier::Internal, &[10]),
        Err(SplitError::NegativeGrossAmount(-50_000))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[0]),
        Err(SplitError::NonPositiveWeight(0))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, 0, 5]),
        Err(SplitError::NonPositiveWeight(0))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Retail, &[10, -3, 5]),
        Err(SplitError::NonPositiveWeight(-3))
    );
}
