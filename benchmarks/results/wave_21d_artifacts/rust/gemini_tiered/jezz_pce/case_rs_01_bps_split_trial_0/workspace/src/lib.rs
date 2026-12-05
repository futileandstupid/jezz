use std::error::Error;
use std::fmt;

const MAX_WEIGHTS: usize = 10_000;
const BPS_DENOMINATOR: i128 = 10_000;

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
    NegativeGrossAmount(i128),
    EmptyWeights,
    TooManyWeights(usize),
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
    DivisionByZero,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SplitError::NegativeGrossAmount(amount) => {
                write!(f, "gross_cents must be non-negative, got {amount}")
            }
            SplitError::EmptyWeights => write!(f, "weights slice must not be empty"),
            SplitError::TooManyWeights(count) => {
                write!(f, "weights slice length {count} exceeds maximum allowed")
            }
            SplitError::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            SplitError::ArithmeticOverflow => write!(f, "integer arithmetic overflow"),
            SplitError::DivisionByZero => write!(f, "division by zero"),
        }
    }
}

impl Error for SplitError {}

fn sum_positive_weights(weights: &[i128]) -> Result<i128, SplitError> {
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

fn compute_base_shares(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<(Vec<i128>, i128), SplitError> {
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut allocated_sum: i128 = 0;
    for &weight in weights {
        let weighted_net = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base_share = weighted_net
            .checked_div(total_weight)
            .ok_or(SplitError::DivisionByZero)?;
        shares_cents.push(base_share);
        allocated_sum = allocated_sum
            .checked_add(base_share)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    Ok((shares_cents, allocated_sum))
}

fn distribute_remainder(shares_cents: &mut [i128], remainder: i128) -> Result<(), SplitError> {
    if remainder < 0 || remainder > (shares_cents.len() as i128) {
        return Err(SplitError::ArithmeticOverflow);
    }
    for (index, share) in shares_cents.iter_mut().enumerate() {
        if (index as i128) >= remainder {
            break;
        }
        *share = share
            .checked_add(1)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    Ok(())
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount(gross_cents));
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
        .ok_or(SplitError::DivisionByZero)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    let (mut shares_cents, allocated_sum) = compute_base_shares(net_cents, weights, total_weight)?;
    let remainder = net_cents
        .checked_sub(allocated_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    distribute_remainder(&mut shares_cents, remainder)?;

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
