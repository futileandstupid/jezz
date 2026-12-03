use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

fn assert_conserved(gross_cents: i128, weights: &[i128], alloc: &SplitAllocation) {
    assert_eq!(alloc.shares_cents.len(), weights.len());
    let shares_sum: i128 = alloc.shares_cents.iter().sum();
    assert_eq!(shares_sum, alloc.net_cents);
    assert_eq!(alloc.fee_cents + shares_sum, gross_cents);
}

#[test]
fn all_fee_tiers_conserve_gross_cents() {
    let gross_cents = 100_000;
    let weights = [1, 2, 3, 4];
    let cases = [
        (FeeTier::Retail, 350),
        (FeeTier::Plus, 200),
        (FeeTier::Prime, 100),
        (FeeTier::Sovereign, 30),
        (FeeTier::Internal, 0),
    ];

    for (tier, expected_fee) in cases {
        let alloc = allocate_bps_split(gross_cents, tier, &weights)
            .expect("valid tier split should succeed");
        assert_eq!(alloc.fee_cents, expected_fee);
        assert_eq!(alloc.net_cents, gross_cents - expected_fee);
        assert_conserved(gross_cents, &weights, &alloc);
    }
}

#[test]
fn retail_fee_with_remainder_prefix_distribution() {
    let gross_cents = 10_000;
    let weights = [1, 1, 1];
    let alloc = allocate_bps_split(gross_cents, FeeTier::Retail, &weights)
        .expect("retail split should succeed");

    assert_eq!(alloc.fee_cents, 35);
    assert_eq!(alloc.net_cents, 9_965);
    assert_eq!(alloc.shares_cents, vec![3_322, 3_322, 3_321]);
    assert_conserved(gross_cents, &weights, &alloc);
}

#[test]
fn internal_tier_zero_fee_weighted_split() {
    let gross_cents = 1_000;
    let weights = [3, 7];
    let alloc = allocate_bps_split(gross_cents, FeeTier::Internal, &weights)
        .expect("internal weighted split should succeed");

    assert_eq!(alloc.fee_cents, 0);
    assert_eq!(alloc.net_cents, 1_000);
    assert_eq!(alloc.shares_cents, vec![300, 700]);
    assert_conserved(gross_cents, &weights, &alloc);
}

#[test]
fn uneven_weights_prefix_remainder() {
    let gross_cents = 100;
    let weights = [1, 2, 4];
    let alloc = allocate_bps_split(gross_cents, FeeTier::Internal, &weights)
        .expect("uneven weighted split should succeed");

    assert_eq!(alloc.fee_cents, 0);
    assert_eq!(alloc.net_cents, 100);
    assert_eq!(alloc.shares_cents, vec![15, 28, 57]);
    assert_conserved(gross_cents, &weights, &alloc);
}

#[test]
fn boundary_zero_gross_and_single_recipient() {
    let zero_weights = [2, 5];
    let zero_alloc = allocate_bps_split(0, FeeTier::Prime, &zero_weights)
        .expect("zero gross cents should succeed");
    assert_eq!(
        zero_alloc,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        }
    );
    assert_conserved(0, &zero_weights, &zero_alloc);

    let single_weights = [1];
    let single_alloc = allocate_bps_split(1_234, FeeTier::Retail, &single_weights)
        .expect("single recipient split should succeed");
    assert_eq!(single_alloc.fee_cents, 4);
    assert_eq!(single_alloc.net_cents, 1_230);
    assert_eq!(single_alloc.shares_cents, vec![1_230]);
    assert_conserved(1_234, &single_weights, &single_alloc);
}

#[test]
fn error_conditions_and_overflow() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Plus, &[1, 1]),
        Err(SplitError::NegativeGrossCents)
    );

    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[]),
        Err(SplitError::EmptyWeights)
    );

    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[1, 0, 2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: 0,
        })
    );

    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Prime, &[1, -5, 2]),
        Err(SplitError::NonPositiveWeight {
            index: 1,
            weight: -5,
        })
    );

    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::ArithmeticOverflow)
    );

    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::ArithmeticOverflow)
    );
}
