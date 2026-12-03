use std::error::Error;
use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;

/// Basis-point fee tiers.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

impl FeeTier {
    /// Returns the exact integer basis-point fee rate for this tier.
    pub const fn bps(self) -> i128 {
        match self {
            Self::Retail => 35,
            Self::Plus => 20,
            Self::Prime => 10,
            Self::Sovereign => 3,
            Self::Internal => 0,
        }
    }
}

/// Result of a basis-point fee deduction and pro-rata cent allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Errors returned by `allocate_bps_split` on invalid input or integer overflow.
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
            Self::NegativeGrossCents { gross_cents } => {
                write!(f, "gross_cents must be non-negative, got {gross_cents}")
            }
            Self::EmptyWeights => write!(f, "weights slice must not be empty"),
            Self::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            Self::ArithmeticOverflow => {
                write!(f, "arithmetic overflow during bps split calculation")
            }
        }
    }
}

impl Error for SplitError {}

/// Computes an exact basis-point fee and pro-rata cent split across weighted recipients.
///
/// Any integer division remainder is distributed as `+1` cent to the first `rem` recipients
/// so that `fee_cents + shares_cents.iter().sum::<i128>() == gross_cents`.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    // Stage 1: Input validation & total weight aggregation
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

    // Stage 2: Exact basis-point fee & net calculation
    let fee_numerator = gross_cents
        .checked_mul(tier.bps())
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator / BPS_DENOMINATOR;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    // Stage 3: Pro-rata base share calculation
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let weighted_net = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base_share = weighted_net / total_weight;
        base_sum = base_sum
            .checked_add(base_share)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base_share);
    }

    // Stage 4: Remainder prefix distribution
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
