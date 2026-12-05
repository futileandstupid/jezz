use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

#[test]
fn test_bps_split_conserves_cents() {
    let cases = [
        (FeeTier::Retail, 35_i128),
        (FeeTier::Plus, 20_i128),
        (FeeTier::Prime, 10_i128),
        (FeeTier::Sovereign, 3_i128),
        (FeeTier::Internal, 0_i128),
    ];

    for (tier, bps) in cases {
        let gross = 10_000_i128;
        let expected_fee = (gross * bps) / 10_000;
        let expected_net = gross - expected_fee;
        let result = allocate_bps_split(gross, tier, &[1, 1, 1]);
        let base = expected_net / 3;
        let rem = (expected_net % 3) as usize;
        let mut expected_shares = vec![base; 3];
        for share in expected_shares.iter_mut().take(rem) {
            *share += 1;
        }
        assert_eq!(
            result,
            Ok(SplitAllocation {
                fee_cents: expected_fee,
                net_cents: expected_net,
                shares_cents: expected_shares,
            })
        );
    }

    // Zero gross amount with multiple weights.
    assert_eq!(
        allocate_bps_split(0, FeeTier::Retail, &[2, 3, 5]),
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0, 0],
        })
    );

    // Remainder distribution: net = 100 - 0 = 100 across weights [1, 1, 1] -> [34, 33, 33].
    let res_rem = allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1]);
    assert_eq!(
        res_rem,
        Ok(SplitAllocation {
            fee_cents: 0,
            net_cents: 100,
            shares_cents: vec![34, 33, 33],
        })
    );

    // Unequal weights with fee deduction: gross = 10_005, Retail (35 bps).
    // fee = (10_005 * 35) / 10_000 = 350_175 / 10_000 = 35.
    // net = 10_005 - 35 = 9_970.
    // weights = [1, 2, 4] (sum = 7): base = [1424, 2848, 5697], sum = 9_969, rem = 1.
    // prefix +1 at index 0 -> [1425, 2848, 5697], sum = 9_970, fee + sum = 10_005.
    let res_unequal = allocate_bps_split(10_005, FeeTier::Retail, &[1, 2, 4]);
    assert_eq!(
        res_unequal,
        Ok(SplitAllocation {
            fee_cents: 35,
            net_cents: 9_970,
            shares_cents: vec![1_425, 2_848, 5_697],
        })
    );
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGross(-1))
    );
    assert_eq!(
        allocate_bps_split(-50_000, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGross(-50_000))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Plus, &[10, 0, 5]),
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
