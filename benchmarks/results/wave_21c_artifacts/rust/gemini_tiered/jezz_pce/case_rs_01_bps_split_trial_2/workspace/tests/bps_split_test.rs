use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn assert_split_conserves(
    gross_cents: i128,
    tier: FeeTier,
    bps: i128,
    weights: &[i128],
    expected_shares: &[i128],
) {
    match allocate_bps_split(gross_cents, tier, weights) {
        Ok(SplitAllocation {
            fee_cents,
            net_cents,
            shares_cents,
        }) => {
            let expected_fee = (gross_cents * bps) / 10_000;
            let expected_net = gross_cents - expected_fee;
            assert_eq!(fee_cents, expected_fee);
            assert_eq!(net_cents, expected_net);
            assert_eq!(shares_cents.as_slice(), expected_shares);
            let total_shares: i128 = shares_cents.iter().sum();
            assert_eq!(fee_cents + total_shares, gross_cents);
        }
        Err(err) => {
            assert!(false, "expected Ok allocation, got Err: {err}");
        }
    }
}

#[test]
fn test_bps_split_conserves_cents() {
    assert_split_conserves(10_000, FeeTier::Retail, 35, &[1, 1, 1], &[3_322, 3_322, 3_321]);
    assert_split_conserves(10_005, FeeTier::Plus, 20, &[2, 3, 5], &[1_998, 2_995, 4_992]);
    assert_split_conserves(
        1_000_000,
        FeeTier::Prime,
        10,
        &[1, 2, 3, 4],
        &[99_900, 199_800, 299_700, 399_600],
    );
    assert_split_conserves(100_000, FeeTier::Sovereign, 3, &[1, 1], &[49_985, 49_985]);
    assert_split_conserves(7, FeeTier::Internal, 0, &[1, 1, 1, 1], &[2, 2, 2, 1]);
    assert_split_conserves(0, FeeTier::Retail, 35, &[5, 10], &[0, 0]);
    assert_split_conserves(999, FeeTier::Retail, 35, &[42], &[996]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossAmount(-1))
    );
    assert_eq!(
        allocate_bps_split(i128::MIN, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGrossAmount(i128::MIN))
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Prime, &[1, 0, 2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[-5, 10]),
        Err(SplitError::NonPositiveWeight {
            index: 0,
            weight: -5,
        })
    );
}
