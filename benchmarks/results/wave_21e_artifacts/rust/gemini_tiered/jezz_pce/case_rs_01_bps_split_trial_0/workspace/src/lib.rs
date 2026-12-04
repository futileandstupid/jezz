use std::fmt;

pub const MAX_WEIGHTS_LEN: usize = 10_000;
pub const BPS_DENOMINATOR: i128 = 10_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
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
            Self::Retail => 35,
            Self::Plus => 20,
            Self::Prime => 10,
            Self::Sovereign => 3,
            Self::Internal => 0,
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
    TooManyWeights { count: usize, max: usize },
    NonPositiveWeight { index: usize, weight: i128 },
    DivisionByZero,
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossCents(gross) => {
                write!(f, "gross_cents must be non-negative, got {gross}")
            }
            Self::EmptyWeights => write!(f, "weights must not be empty"),
            Self::TooManyWeights { count, max } => {
                write!(f, "weights length {count} exceeds maximum {max}")
            }
            Self::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            Self::DivisionByZero => write!(f, "division by zero"),
            Self::ArithmeticOverflow => write!(f, "arithmetic overflow during split calculation"),
        }
    }
}

impl std::error::Error for SplitError {}

fn validate_and_sum_weights(weights: &[i128]) -> Result<i128, SplitError> {
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.len() > MAX_WEIGHTS_LEN {
        return Err(SplitError::TooManyWeights {
            count: weights.len(),
            max: MAX_WEIGHTS_LEN,
        });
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
        return Err(SplitError::DivisionByZero);
    }
    Ok(total_weight)
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents(gross_cents));
    }
    let total_weight = validate_and_sum_weights(weights)?;
    if BPS_DENOMINATOR == 0 {
        return Err(SplitError::DivisionByZero);
    }
    let fee_numerator = gross_cents
        .checked_mul(tier.bps())
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::DivisionByZero)?;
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
            .ok_or(SplitError::DivisionByZero)?;
        base_sum = base_sum
            .checked_add(base_share)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base_share);
    }

    let remainder = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let rem_count = match usize::try_from(remainder) {
        Ok(count) => count,
        Err(_err) => return Err(SplitError::ArithmeticOverflow),
    };
    for share in shares_cents.iter_mut().take(rem_count) {
        *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
    }

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
