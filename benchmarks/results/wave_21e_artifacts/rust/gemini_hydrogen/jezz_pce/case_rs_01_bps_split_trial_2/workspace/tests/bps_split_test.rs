use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

#[test]
fn test_bps_split_conserves_cents() {
    let tiers = [
        (FeeTier::Retail, 35_i128),
        (FeeTier::Plus, 20_i128),
        (FeeTier::Prime, 10_i128),
        (FeeTier::Sovereign, 3_i128),
        (FeeTier::Internal, 0_i128),
    ];

    for (tier, bps) in tiers {
        let alloc: SplitAllocation = allocate_bps_split(10_000, tier, &[1, 2, 3]).unwrap();
        let expected_fee = (10_000_i128 * bps) / 10_000;
        let expected_net = 10_000 - expected_fee;
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, expected_net);
        let sum_shares: i128 = alloc.shares_cents.iter().sum();
        assert_eq!(alloc.fee_cents + sum_shares, 10_000);
        assert_eq!(sum_shares, alloc.net_cents);
    }

    let rem1 = allocate_bps_split(100, FeeTier::Internal, &[1, 1, 1]).unwrap();
    assert_eq!(rem1.fee_cents, 0);
    assert_eq!(rem1.net_cents, 100);
    assert_eq!(rem1.shares_cents, vec![34, 33, 33]);
    assert_eq!(rem1.fee_cents + rem1.shares_cents.iter().sum::<i128>(), 100);

    let rem2 = allocate_bps_split(101, FeeTier::Internal, &[1, 1, 1]).unwrap();
    assert_eq!(rem2.shares_cents, vec![34, 34, 33]);
    assert_eq!(rem2.fee_cents + rem2.shares_cents.iter().sum::<i128>(), 101);

    let zero = allocate_bps_split(0, FeeTier::Retail, &[5, 10]).unwrap();
    assert_eq!(zero.fee_cents, 0);
    assert_eq!(zero.net_cents, 0);
    assert_eq!(zero.shares_cents, vec![0, 0]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGross(-1))
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[10, 0, 5]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0
        })
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, 5, -3]),
        Err(SplitError::NonPositiveWeight {
            index: 2,
            weight: -3
        })
    );
}
