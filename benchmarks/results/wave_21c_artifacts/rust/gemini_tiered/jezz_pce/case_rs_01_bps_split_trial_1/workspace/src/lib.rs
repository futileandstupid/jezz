use std::error::Error;
use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;
const MAX_WEIGHTS: usize = 65_536;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

impl FeeTier {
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

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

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
            SplitError::NegativeGrossCents(amount) => {
                write!(f, "gross_cents must be non-negative, got {amount}")
            }
            SplitError::EmptyWeights => write!(f, "weights must not be empty"),
            SplitError::TooManyWeights(count) => {
                write!(f, "weights length {count} exceeds maximum allowed")
            }
            SplitError::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            SplitError::ArithmeticOverflow => write!(f, "arithmetic overflow during allocation"),
        }
    }
}

impl Error for SplitError {}

fn sum_positive_weights(weights: &[i128]) -> Result<i128, SplitError> {
    let mut total: i128 = 0;
    for (index, &weight) in weights.iter().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        total = total
            .checked_add(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    Ok(total)
}

fn compute_base_shares(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<(Vec<i128>, i128), SplitError> {
    if total_weight == 0 {
        return Err(SplitError::ArithmeticOverflow);
    }
    let mut shares = Vec::with_capacity(weights.len());
    let mut allocated: i128 = 0;
    for &weight in weights {
        let weighted = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = weighted
            .checked_div(total_weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        allocated = allocated
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares.push(base);
    }
    let remainder = net_cents
        .checked_sub(allocated)
        .ok_or(SplitError::ArithmeticOverflow)?;
    Ok((shares, remainder))
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents(gross_cents));
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.len() > MAX_WEIGHTS {
        return Err(SplitError::TooManyWeights(weights.len()));
    }

    let total_weight = sum_positive_weights(weights)?;
    let fee_numerator = gross_cents
        .checked_mul(tier.bps())
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    let (mut shares_cents, remainder) = compute_base_shares(net_cents, weights, total_weight)?;
    let rem_count = match usize::try_from(remainder) {
        Ok(count) => count,
        Err(_err) => return Err(SplitError::ArithmeticOverflow),
    };
    if rem_count > shares_cents.len() {
        return Err(SplitError::ArithmeticOverflow);
    }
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
