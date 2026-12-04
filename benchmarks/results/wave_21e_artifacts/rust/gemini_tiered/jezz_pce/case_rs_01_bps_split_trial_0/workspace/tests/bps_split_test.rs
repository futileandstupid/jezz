use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn check_split_case(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
    expected_fee: i128,
    expected_net: i128,
    expected_shares: Vec<i128>,
) {
    let result = allocate_bps_split(gross_cents, tier, weights);
    let expected = SplitAllocation {
        fee_cents: expected_fee,
        net_cents: expected_net,
        shares_cents: expected_shares,
    };
    assert_eq!(result, Ok(expected));
    if let Ok(alloc) = result {
        let total_shares: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(alloc.fee_cents + total_shares, gross_cents);
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    check_split_case(10_000, FeeTier::Retail, &[1, 1, 1], 35, 9_965, vec![3_322, 3_322, 3_321]);
    check_split_case(1_000, FeeTier::Plus, &[1, 2, 3], 2, 998, vec![167, 332, 499]);
    check_split_case(0, FeeTier::Prime, &[5, 5], 0, 0, vec![0, 0]);
    check_split_case(
        10_000,
        FeeTier::Sovereign,
        &[1, 1, 1, 1],
        3,
        9_997,
        vec![2_500, 2_499, 2_499, 2_499],
    );
    check_split_case(100, FeeTier::Internal, &[3, 7], 0, 100, vec![30, 70]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossCents(-1))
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
        allocate_bps_split(1_000, FeeTier::Sovereign, &[-5, 10]),
        Err(SplitError::NonPositiveWeight {
            index: 0,
            weight: -5,
        })
    );
}
