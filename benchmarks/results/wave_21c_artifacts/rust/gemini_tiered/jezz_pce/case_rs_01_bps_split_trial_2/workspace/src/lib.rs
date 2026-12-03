use std::fmt;

const BPS_DENOMINATOR: i128 = 10_000;
const MAX_WEIGHTS_LEN: usize = 10_000;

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
    WeightsLimitExceeded(usize),
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
    DivisionByZero,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossAmount(gross) => write!(f, "gross amount must be non-negative: {gross}"),
            Self::EmptyWeights => write!(f, "weights slice must not be empty"),
            Self::WeightsLimitExceeded(len) => write!(f, "weights length exceeds limit: {len}"),
            Self::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive: {weight}")
            }
            Self::ArithmeticOverflow => write!(f, "arithmetic overflow during basis-point split"),
            Self::DivisionByZero => write!(f, "total weight must not be zero"),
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
    if total == 0 {
        return Err(SplitError::DivisionByZero);
    }
    Ok(total)
}

fn compute_fee_and_net(gross_cents: i128, bps: i128) -> Result<(i128, i128), SplitError> {
    if BPS_DENOMINATOR == 0 {
        return Err(SplitError::DivisionByZero);
    }
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::DivisionByZero)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    Ok((fee_cents, net_cents))
}

fn distribute_net_shares(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<Vec<i128>, SplitError> {
    if total_weight == 0 {
        return Err(SplitError::DivisionByZero);
    }
    let mut shares = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let scaled = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = scaled
            .checked_div(total_weight)
            .ok_or(SplitError::DivisionByZero)?;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares.push(base);
    }
    let mut remainder = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for share in &mut shares {
        if remainder <= 0 {
            break;
        }
        *share = share.checked_add(1).ok_or(SplitError::ArithmeticOverflow)?;
        remainder -= 1;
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
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.len() > MAX_WEIGHTS_LEN {
        return Err(SplitError::WeightsLimitExceeded(weights.len()));
    }
    let total_weight = sum_positive_weights(weights)?;
    let bps = tier_bps(tier);
    let (fee_cents, net_cents) = compute_fee_and_net(gross_cents, bps)?;
    let shares_cents = distribute_net_shares(net_cents, weights, total_weight)?;
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
