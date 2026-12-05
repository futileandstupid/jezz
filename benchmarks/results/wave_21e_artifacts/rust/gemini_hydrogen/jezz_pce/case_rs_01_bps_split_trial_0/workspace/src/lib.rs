/// Fee tier in basis points (1 bps = 0.01%).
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

/// Domain errors for basis-point fee deduction and pro-rata allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents(i128),
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
    DivisionByZero,
}

const BPS_DENOMINATOR: i128 = 10_000;

fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn sum_weights(weights: &[i128]) -> Result<i128, SplitError> {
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
    if total_weight == 0 {
        return Err(SplitError::DivisionByZero);
    }
    Ok(total_weight)
}

fn distribute_shares(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<Vec<i128>, SplitError> {
    if total_weight == 0 {
        return Err(SplitError::DivisionByZero);
    }
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut allocated: i128 = 0;
    for &weight in weights {
        let base = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?
            .checked_div(total_weight)
            .ok_or(SplitError::DivisionByZero)?;
        shares_cents.push(base);
        allocated = allocated
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    let rem = net_cents
        .checked_sub(allocated)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let Ok(rem_count) = usize::try_from(rem) else {
        return Err(SplitError::ArithmeticOverflow);
    };
    for share in shares_cents.iter_mut().take(rem_count) {
        *share = share
            .checked_add(1)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    Ok(shares_cents)
}

/// Deducts the tier basis-point fee from `gross_cents` and allocates `net_cents`
/// pro-rata across `weights`, distributing remainder cents to the prefix.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents(gross_cents));
    }
    let total_weight = sum_weights(weights)?;
    let bps = tier_bps(tier);
    let fee_cents = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::DivisionByZero)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let shares_cents = distribute_shares(net_cents, weights, total_weight)?;
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
