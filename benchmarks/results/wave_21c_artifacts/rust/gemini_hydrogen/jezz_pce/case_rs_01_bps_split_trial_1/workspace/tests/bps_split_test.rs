use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn expected_allocation(gross_cents: i128, bps: i128, weights: &[i128]) -> SplitAllocation {
    let fee_cents = (gross_cents * bps) / 10_000;
    let net_cents = gross_cents - fee_cents;
    let total_weight: i128 = weights.iter().sum();
    let mut shares_cents: Vec<i128> = weights
        .iter()
        .map(|w| (net_cents * *w) / total_weight)
        .collect();
    let base_sum: i128 = shares_cents.iter().sum();
    let rem = (net_cents - base_sum) as usize;
    for share in shares_cents.iter_mut().take(rem) {
        *share += 1;
    }
    SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    let cases: &[(i128, FeeTier, i128, &[i128])] = &[
        (0, FeeTier::Retail, 35, &[1]),
        (0, FeeTier::Internal, 0, &[1, 2, 3]),
        (10_000, FeeTier::Retail, 35, &[1, 1]),
        (100, FeeTier::Internal, 0, &[1, 1, 1]),
        (100, FeeTier::Internal, 0, &[1, 1, 1, 1, 1, 1, 1]),
        (1_000_000, FeeTier::Plus, 20, &[3, 5, 11]),
        (250_007, FeeTier::Prime, 10, &[7, 13, 29, 31]),
        (99_999, FeeTier::Sovereign, 3, &[10, 20, 30, 40]),
        (1, FeeTier::Retail, 35, &[1, 1, 1]),
    ];

    for &(gross_cents, tier, bps, weights) in cases {
        let expected = expected_allocation(gross_cents, bps, weights);
        let result = allocate_bps_split(gross_cents, tier, weights);
        assert_eq!(result, Ok(expected.clone()));
        let sum_shares: i128 = expected.shares_cents.iter().sum();
        assert_eq!(sum_shares, expected.net_cents);
        assert_eq!(expected.fee_cents + sum_shares, gross_cents);
    }
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossAmount(-1))
    );
    assert_eq!(
        allocate_bps_split(-10_000, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGrossAmount(-10_000))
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
        allocate_bps_split(10_000, FeeTier::Sovereign, &[10, 0, 5]),
        Err(SplitError::NonPositiveWeight { index: 1, weight: 0 })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Retail, &[10, -5, 5]),
        Err(SplitError::NonPositiveWeight { index: 1, weight: -5 })
    );
}
