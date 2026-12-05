use std::error::Error;
use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;
const MAX_WEIGHTS: usize = 100_000;

/// Fee tier determining the basis-point deduction rate.
///
/// Rates: Retail = 35 bps, Plus = 20 bps, Prime = 10 bps,
/// Sovereign = 3 bps, Internal = 0 bps.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

/// Result of deducting a basis-point fee and splitting the net amount pro-rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Domain errors returned by basis-point fee deduction and pro-rata splitting.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents(i128),
    EmptyWeights,
    TooManyWeights(usize),
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossCents(amount) => {
                write!(f, "gross_cents must be non-negative, got {amount}")
            }
            Self::EmptyWeights => write!(f, "weights slice must not be empty"),
            Self::TooManyWeights(len) => {
                write!(f, "weights slice length {len} exceeds maximum allowed")
            }
            Self::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            Self::ArithmeticOverflow => write!(f, "arithmetic overflow during split calculation"),
        }
    }
}

impl Error for SplitError {}

fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn sum_positive_weights(weights: &[i128]) -> Result<i128, SplitError> {
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.len() > MAX_WEIGHTS {
        return Err(SplitError::TooManyWeights(weights.len()));
    }
    let mut total_weight: i128 = 0;
    for (index, &weight) in weights.iter().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        total_weight = total_weight
            .checked_add(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    if total_weight == 0 {
        return Err(SplitError::ArithmeticOverflow);
    }
    Ok(total_weight)
}

/// Deducts the tier basis-point fee from `gross_cents` and splits the net
/// amount pro-rata across `weights`, assigning remainder cents `+1` to the
/// prefix `0 .. rem`.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents(gross_cents));
    }
    let total_weight = sum_positive_weights(weights)?;
    let bps = tier_bps(tier);
    let fee_cents = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?
        / BPS_DENOMINATOR;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let base = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?
            / total_weight;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
    }

    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for (idx, share) in shares_cents.iter_mut().enumerate() {
        if (idx as i128) < rem {
            *share = share
                .checked_add(1)
                .ok_or(SplitError::ArithmeticOverflow)?;
        }
    }

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
