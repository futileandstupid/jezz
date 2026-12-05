use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;
const MAX_WEIGHTS: usize = 10_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount(i128),
    EmptyWeights,
    TooManyWeights(usize),
    NonPositiveWeight { index: usize, weight: i128 },
    DivisionByZero,
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossAmount(amount) => {
                write!(f, "gross amount must be non-negative, got {amount}")
            }
            Self::EmptyWeights => write!(f, "weights slice must not be empty"),
            Self::TooManyWeights(count) => {
                write!(f, "weights slice length {count} exceeds maximum allowed")
            }
            Self::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            Self::DivisionByZero => write!(f, "divisor must not be zero"),
            Self::ArithmeticOverflow => write!(f, "i128 arithmetic overflow during split"),
        }
    }
}

impl std::error::Error for SplitError {}

fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn checked_div_i128(numerator: i128, denominator: i128) -> Result<i128, SplitError> {
    if denominator == 0 {
        return Err(SplitError::DivisionByZero);
    }
    numerator
        .checked_div(denominator)
        .ok_or(SplitError::ArithmeticOverflow)
}

fn validate_and_sum_weights(weights: &[i128]) -> Result<i128, SplitError> {
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.len() > MAX_WEIGHTS {
        return Err(SplitError::TooManyWeights(weights.len()));
    }
    let mut sum: i128 = 0;
    for (index, &weight) in weights.iter().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        sum = sum
            .checked_add(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    Ok(sum)
}

fn compute_shares(
    net_cents: i128,
    weights: &[i128],
    weight_sum: i128,
) -> Result<Vec<i128>, SplitError> {
    let mut shares = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let scaled = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = checked_div_i128(scaled, weight_sum)?;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares.push(base);
    }
    let remainder = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for (idx, share) in shares.iter_mut().enumerate() {
        if (idx as i128) < remainder {
            *share = share
                .checked_add(1)
                .ok_or(SplitError::ArithmeticOverflow)?;
        }
    }
    Ok(shares)
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount(gross_cents));
    }
    let weight_sum = validate_and_sum_weights(weights)?;
    let bps = tier_bps(tier);
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = checked_div_i128(fee_numerator, BPS_DENOMINATOR)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let shares_cents = compute_shares(net_cents, weights, weight_sum)?;
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
