use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

fn tier_bps(tier: FeeTier) -> i128 {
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
        let bps = tier_bps(tier);
        let expected_fee = (gross_cents * bps) / 10_000;
        let expected_net = gross_cents - expected_fee;
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, expected_net);
        assert_eq!(alloc.shares_cents.len(), weights.len());

        let weight_sum: i128 = weights.iter().sum();
        let mut base_sum: i128 = 0;
        let mut expected_shares = Vec::with_capacity(weights.len());
        for &w in weights {
            let base = (expected_net * w) / weight_sum;
            base_sum += base;
            expected_shares.push(base);
        }
        let rem = expected_net - base_sum;
        assert!(rem >= 0);
        for share in expected_shares.iter_mut().take(rem as usize) {
            *share += 1;
        }

        assert_eq!(alloc.shares_cents, expected_shares);
        let share_sum: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(share_sum, alloc.net_cents);
        assert_eq!(alloc.fee_cents + share_sum, gross_cents);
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
        (0, &[1, 2, 3]),
        (1, &[1, 1, 1]),
        (10_000, &[1, 1, 1]),
        (100_000, &[2, 3, 5]),
        (123_456_789, &[7, 11, 13, 17]),
        (9_999, &[1, 2, 3, 4]),
    ];

    for &tier in &tiers {
        for &(gross, weights) in cases {
            assert_split_invariants(gross, tier, weights);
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
        Err(SplitError::NegativeGrossCents(-1))
    );
    assert_eq!(
        allocate_bps_split(-10_000, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGrossCents(-10_000))
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Prime, &[0]),
        Err(SplitError::NonPositiveWeight {
            index: 0,
            weight: 0,
        })
    );
    assert_eq!(
        allocate_bps_split(10_000, FeeTier::Sovereign, &[5, -3, 2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -3,
        })
    );
}
