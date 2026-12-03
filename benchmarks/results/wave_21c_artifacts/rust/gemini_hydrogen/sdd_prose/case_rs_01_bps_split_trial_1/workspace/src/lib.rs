use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;

/// Tiered basis-point fee schedule.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

/// Exact integer cent allocation resulting from a basis-point fee and pro-rata split.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Errors returned by [`allocate_bps_split`] on invalid inputs or arithmetic overflow.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount,
    EmptyWeights,
    NonPositiveWeight,
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossAmount => f.write_str("gross_cents must be non-negative"),
            Self::EmptyWeights => f.write_str("weights must not be empty"),
            Self::NonPositiveWeight => f.write_str("all weights must be strictly positive"),
            Self::ArithmeticOverflow => f.write_str("arithmetic overflow during split calculation"),
        }
    }
}

impl std::error::Error for SplitError {}

const fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn validate_and_sum_weights(gross_cents: i128, weights: &[i128]) -> Result<i128, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount);
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.iter().any(|&w| w <= 0) {
        return Err(SplitError::NonPositiveWeight);
    }
    weights
        .iter()
        .try_fold(0_i128, |acc, &w| acc.checked_add(w))
        .ok_or(SplitError::ArithmeticOverflow)
}

fn compute_fee_and_net(gross_cents: i128, bps: i128) -> Result<(i128, i128), SplitError> {
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    Ok((fee_cents, net_cents))
}

fn distribute_pro_rata(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<Vec<i128>, SplitError> {
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;

    for &w in weights {
        let numerator = net_cents
            .checked_mul(w)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = numerator
            .checked_div(total_weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
    }

    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;

    for share in shares_cents.iter_mut().take(rem_count) {
        *share = share
            .checked_add(1)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }

    Ok(shares_cents)
}

/// Computes a tiered basis-point fee and distributes the remaining net cents pro-rata
/// across `weights` using exact `i128` arithmetic.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    let total_weight = validate_and_sum_weights(gross_cents, weights)?;
    let bps = tier_bps(tier);
    let (fee_cents, net_cents) = compute_fee_and_net(gross_cents, bps)?;
    let shares_cents = distribute_pro_rata(net_cents, weights, total_weight)?;

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
