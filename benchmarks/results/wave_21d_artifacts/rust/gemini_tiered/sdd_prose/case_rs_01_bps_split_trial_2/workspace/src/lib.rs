use std::error::Error;
use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;

/// Tiered basis-point fee schedule.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

impl FeeTier {
    /// Returns the exact integer basis points for this fee tier.
    const fn bps(self) -> i128 {
        match self {
            FeeTier::Retail => 35,
            FeeTier::Plus => 20,
            FeeTier::Prime => 10,
            FeeTier::Sovereign => 3,
            FeeTier::Internal => 0,
        }
    }
}

/// Result of deducting a basis-point fee and allocating net cents pro-rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Errors returned by [`allocate_bps_split`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents { gross_cents: i128 },
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SplitError::NegativeGrossCents { gross_cents } => {
                write!(f, "gross_cents must be non-negative, got {gross_cents}")
            }
            SplitError::EmptyWeights => write!(f, "weights must not be empty"),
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

/// Validates inputs and returns the checked sum of all weights.
fn validate_and_sum_weights(gross_cents: i128, weights: &[i128]) -> Result<i128, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents { gross_cents });
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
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
    Ok(total_weight)
}

/// Computes exact integer `(fee_cents, net_cents)` using checked `i128` arithmetic.
fn compute_fee_and_net(gross_cents: i128, tier: FeeTier) -> Result<(i128, i128), SplitError> {
    let bps = tier.bps();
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

/// Deducts a basis-point fee from `gross_cents` and allocates `net_cents` pro-rata by `weights`.
///
/// Any remainder cents from integer division are distributed as `+1` cent to prefix indices
/// `0 .. rem - 1`, strictly conserving `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    let total_weight = validate_and_sum_weights(gross_cents, weights)?;
    let (fee_cents, net_cents) = compute_fee_and_net(gross_cents, tier)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;

    for &weight in weights {
        let scaled = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base_share = scaled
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
    let rem_usize = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;
    if rem_usize > shares_cents.len() {
        return Err(SplitError::ArithmeticOverflow);
    }

    for share in shares_cents.iter_mut().take(rem_usize) {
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
