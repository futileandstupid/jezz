use bps_split_rs::{FeeTier, SplitAllocation, SplitError, allocate_bps_split};

fn assert_conservation(gross_cents: i128, weights: &[i128], allocation: &SplitAllocation) {
    assert_eq!(allocation.shares_cents.len(), weights.len());
    let shares_sum: i128 = allocation.shares_cents.iter().sum();
    assert_eq!(shares_sum, allocation.net_cents);
    assert_eq!(allocation.fee_cents + shares_sum, gross_cents);
}

#[test]
fn retail_split_with_single_cent_remainder() {
    let weights = [1, 1];
    let allocation = allocate_bps_split(10_000, FeeTier::Retail, &weights)
        .expect("valid retail split should succeed");
    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 35,
            net_cents: 9_965,
            shares_cents: vec![4_983, 4_982],
        }
    );
    assert_conservation(10_000, &weights, &allocation);
}

#[test]
fn internal_tier_zero_fee_and_remainders() {
    let weights = [1, 1, 1];

    let alloc_100 = allocate_bps_split(100, FeeTier::Internal, &weights)
        .expect("valid internal split for 100 should succeed");
    assert_eq!(
        alloc_100,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 100,
            shares_cents: vec![34, 33, 33],
        }
    );
    assert_conservation(100, &weights, &alloc_100);

    let alloc_101 = allocate_bps_split(101, FeeTier::Internal, &weights)
        .expect("valid internal split for 101 should succeed");
    assert_eq!(
        alloc_101,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 101,
            shares_cents: vec![34, 34, 33],
        }
    );
    assert_conservation(101, &weights, &alloc_101);

    let alloc_1000 = allocate_bps_split(1_000, FeeTier::Internal, &weights)
        .expect("valid internal split for 1000 should succeed");
    assert_eq!(
        alloc_1000,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 1_000,
            shares_cents: vec![334, 333, 333],
        }
    );
    assert_conservation(1_000, &weights, &alloc_1000);
}

#[test]
fn plus_prime_and_sovereign_fee_tiers() {
    let gross_cents = 100_000;
    let weights = [3, 1];

    let plus = allocate_bps_split(gross_cents, FeeTier::Plus, &weights)
        .expect("plus tier split should succeed");
    assert_eq!(plus.fee_cents, 200);
    assert_eq!(plus.net_cents, 99_800);
    assert_eq!(plus.shares_cents, vec![74_850, 24_950]);
    assert_conservation(gross_cents, &weights, &plus);

    let prime = allocate_bps_split(gross_cents, FeeTier::Prime, &weights)
        .expect("prime tier split should succeed");
    assert_eq!(prime.fee_cents, 100);
    assert_eq!(prime.net_cents, 99_900);
    assert_eq!(prime.shares_cents, vec![74_925, 24_975]);
    assert_conservation(gross_cents, &weights, &prime);

    let sovereign = allocate_bps_split(gross_cents, FeeTier::Sovereign, &weights)
        .expect("sovereign tier split should succeed");
    assert_eq!(sovereign.fee_cents, 30);
    assert_eq!(sovereign.net_cents, 99_970);
    assert_eq!(sovereign.shares_cents, vec![74_978, 24_992]);
    assert_conservation(gross_cents, &weights, &sovereign);
}

#[test]
fn zero_gross_cents_succeeds() {
    let weights = [2, 3];
    let allocation = allocate_bps_split(0, FeeTier::Retail, &weights)
        .expect("zero gross cents should succeed");
    assert_eq!(
        allocation,
        SplitAllocation {
            fee_cents: 0,
            net_cents: 0,
            shares_cents: vec![0, 0],
        }
    );
    assert_conservation(0, &weights, &allocation);
}

#[test]
fn validation_errors_and_precedence() {
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[1, 2]),
        Err(SplitError::NegativeGrossCents)
    );
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[]),
        Err(SplitError::NegativeGrossCents)
    );
    assert_eq!(
        allocate_bps_split(-1, FeeTier::Prime, &[0]),
        Err(SplitError::NegativeGrossCents)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Plus, &[]),
        Err(SplitError::EmptyWeights)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, 0]),
        Err(SplitError::NonPositiveWeight)
    );
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Sovereign, &[10, -5]),
        Err(SplitError::NonPositiveWeight)
    );
}

#[test]
fn overflow_safety() {
    assert_eq!(
        allocate_bps_split(1_000, FeeTier::Internal, &[i128::MAX, 1]),
        Err(SplitError::Overflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Retail, &[1]),
        Err(SplitError::Overflow)
    );
    assert_eq!(
        allocate_bps_split(i128::MAX, FeeTier::Internal, &[2, 3]),
        Err(SplitError::Overflow)
    );
}
