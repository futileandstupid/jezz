/// Maximum number of recipient weights allowed in a single split.
const MAX_WEIGHTS: usize = 10_000;

/// Basis-point denominator (100% = 10_000 bps).
const BPS_DENOMINATOR: i128 = 10_000;

/// Fee tier determining the basis-point fee rate.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,
    Plus,
    Prime,
    Sovereign,
    Internal,
}

impl FeeTier {
    /// Returns the basis-point rate (out of 10_000) for this fee tier.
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

/// Result of deducting a basis-point fee and splitting the net amount pro-rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Domain errors for basis-point fee deduction and pro-rata split allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents(i128),
    EmptyWeights,
    TooManyWeights(usize),
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
    DivisionByZero,
}

fn validate_and_sum_weights(weights: &[i128]) -> Result<i128, SplitError> {
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.len() > MAX_WEIGHTS {
        return Err(SplitError::TooManyWeights(weights.len()));
    }
    let mut sum = 0_i128;
    for (index, &weight) in weights.iter().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        sum = sum
            .checked_add(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    if sum == 0 {
        return Err(SplitError::DivisionByZero);
    }
    Ok(sum)
}

fn compute_pro_rata_shares(
    net_cents: i128,
    weights: &[i128],
    weight_sum: i128,
) -> Result<Vec<i128>, SplitError> {
    if weight_sum == 0 {
        return Err(SplitError::DivisionByZero);
    }
    let mut shares = Vec::with_capacity(weights.len());
    let mut base_sum = 0_i128;
    for &weight in weights {
        let numerator = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = numerator
            .checked_div(weight_sum)
            .ok_or(SplitError::DivisionByZero)?;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares.push(base);
    }
    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for (idx, share) in shares.iter_mut().enumerate() {
        if (idx as i128) >= rem {
            break;
        }
        *share = share
            .checked_add(1)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    Ok(shares)
}

/// Deducts the tier basis-point fee from `gross_cents` and splits the net amount pro-rata.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents(gross_cents));
    }
    let weight_sum = validate_and_sum_weights(weights)?;
    let fee_numerator = gross_cents
        .checked_mul(tier.bps())
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::DivisionByZero)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let shares_cents = compute_pro_rata_shares(net_cents, weights, weight_sum)?;
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
