use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn assert_bps_split_case(gross_cents: i128, tier: FeeTier, bps: i128, weights: &[i128]) {
    let expected_fee = (gross_cents * bps) / 10_000;
    let expected_net = gross_cents - expected_fee;
    let total_weight: i128 = weights.iter().sum();
    let mut expected_shares: Vec<i128> = weights
        .iter()
        .map(|w| (expected_net * *w) / total_weight)
        .collect();
    let base_sum: i128 = expected_shares.iter().sum();
    let rem = expected_net - base_sum;
    for share in expected_shares.iter_mut().take(rem as usize) {
        *share += 1;
    }
    let expected = SplitAllocation {
        fee_cents: expected_fee,
        net_cents: expected_net,
        shares_cents: expected_shares,
    };
    let actual = allocate_bps_split(gross_cents, tier, weights);
    assert_eq!(actual, Ok(expected));
    if let Ok(alloc) = actual {
        let shares_sum: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(alloc.fee_cents + shares_sum, gross_cents);
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    assert_bps_split_case(0, FeeTier::Retail, 35, &[1, 2, 3]);
    assert_bps_split_case(10_000, FeeTier::Retail, 35, &[1, 1, 1]);
    assert_bps_split_case(10_000, FeeTier::Plus, 20, &[2, 3, 5]);
    assert_bps_split_case(10_001, FeeTier::Prime, 10, &[1, 1, 1]);
    assert_bps_split_case(123_456, FeeTier::Sovereign, 3, &[7, 11, 13, 17]);
    assert_bps_split_case(99_999, FeeTier::Internal, 0, &[4, 5, 6]);
    assert_bps_split_case(1, FeeTier::Internal, 0, &[1, 1]);
    assert_bps_split_case(1_000_000_000_000, FeeTier::Retail, 35, &[3, 5, 8, 13]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGross(-1))
    );
    assert_eq!(
        allocate_bps_split(-10_000, FeeTier::Internal, &[5]),
        Err(SplitError::NegativeGross(-10_000))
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
    assert!(allocate_bps_split(-5, FeeTier::Retail, &[]).is_err());
}
