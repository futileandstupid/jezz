use std::error::Error;
use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;

/// Fee schedule tiers expressed in basis points (1 bps = 0.01%).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

impl FeeTier {
    /// Returns the basis-point rate for this fee tier.
    pub const fn bps(self) -> i128 {
        match self {
            FeeTier::Retail => 35,
            FeeTier::Plus => 20,
            FeeTier::Prime => 10,
            FeeTier::Sovereign => 3,
            FeeTier::Internal => 0,
        }
    }
}

/// Result of deducting a basis-point fee and splitting net cents pro-rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Errors returned by [`allocate_bps_split`] on invalid inputs or overflow.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount { gross_cents: i128 },
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SplitError::NegativeGrossAmount { gross_cents } => {
                write!(f, "gross amount must be non-negative, got {gross_cents}")
            }
            SplitError::EmptyWeights => write!(f, "weights slice must not be empty"),
            SplitError::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            SplitError::ArithmeticOverflow => {
                write!(f, "arithmetic overflow during split calculation")
            }
        }
    }
}

impl Error for SplitError {}

/// Deducts a basis-point fee from `gross_cents` and allocates `net_cents` across `weights`
/// using exact integer arithmetic, distributing any remainder cents to prefix indices.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount { gross_cents });
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }

    let mut total_weight: i128 = 0;
    for (index, weight) in weights.iter().copied().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        total_weight = total_weight
            .checked_add(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }

    let fee_numerator = gross_cents
        .checked_mul(tier.bps())
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let weighted_net = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base_share = weighted_net
            .checked_div(total_weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        base_sum = base_sum
            .checked_add(base_share)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base_share);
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

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
