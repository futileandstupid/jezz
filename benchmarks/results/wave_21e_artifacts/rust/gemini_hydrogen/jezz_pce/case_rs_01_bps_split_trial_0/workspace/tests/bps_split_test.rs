use bps_split_rs::{allocate_bps_split, FeeTier, SplitAllocation, SplitError};

#[test]
fn test_bps_split_conserves_cents() {
    let retail = allocate_bps_split(10_000, FeeTier::Retail, &[1, 1, 1]).unwrap();
    assert_eq!(retail.fee_cents, 35);
    assert_eq!(retail.net_cents, 9_965);
    assert_eq!(retail.shares_cents, vec![3_322, 3_322, 3_321]);
    assert_eq!(
        retail.fee_cents + retail.shares_cents.iter().sum::<i128>(),
        10_000
    );

    let plus = allocate_bps_split(10_000, FeeTier::Plus, &[2, 3, 5]).unwrap();
    assert_eq!(plus.fee_cents, 20);
    assert_eq!(plus.net_cents, 9_980);
    assert_eq!(plus.shares_cents, vec![1_996, 2_994, 4_990]);
    assert_eq!(
        plus.fee_cents + plus.shares_cents.iter().sum::<i128>(),
        10_000
    );

    let prime = allocate_bps_split(1_000, FeeTier::Prime, &[1, 2, 4]).unwrap();
    assert_eq!(prime.fee_cents, 1);
    assert_eq!(prime.net_cents, 999);
    assert_eq!(prime.shares_cents, vec![143, 286, 570]);
    assert_eq!(
        prime.fee_cents + prime.shares_cents.iter().sum::<i128>(),
        1_000
    );

    let sovereign = allocate_bps_split(100_000, FeeTier::Sovereign, &[3, 3, 3, 3]).unwrap();
    assert_eq!(sovereign.fee_cents, 30);
    assert_eq!(sovereign.net_cents, 99_970);
    assert_eq!(
        sovereign.shares_cents,
        vec![24_993, 24_993, 24_992, 24_992]
    );
    assert_eq!(
        sovereign.fee_cents + sovereign.shares_cents.iter().sum::<i128>(),
        100_000
    );

    let internal = allocate_bps_split(101, FeeTier::Internal, &[1, 1, 1, 1]).unwrap();
    assert_eq!(internal.fee_cents, 0);
    assert_eq!(internal.net_cents, 101);
    assert_eq!(internal.shares_cents, vec![26, 25, 25, 25]);
    assert_eq!(
        internal.fee_cents + internal.shares_cents.iter().sum::<i128>(),
        101
    );

    let zero_gross: SplitAllocation = allocate_bps_split(0, FeeTier::Retail, &[5, 10]).unwrap();
    assert_eq!(zero_gross.fee_cents, 0);
    assert_eq!(zero_gross.net_cents, 0);
    assert_eq!(zero_gross.shares_cents, vec![0, 0]);
}

#[test]
fn test_bps_split_rejects_invalid_inputs() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Retail, &[1, 2]),
        Err(SplitError::NegativeGrossCents(-1))
    );
    assert_eq!(
        allocate_bps_split(-500, FeeTier::Internal, &[1]),
        Err(SplitError::NegativeGrossCents(-500))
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
