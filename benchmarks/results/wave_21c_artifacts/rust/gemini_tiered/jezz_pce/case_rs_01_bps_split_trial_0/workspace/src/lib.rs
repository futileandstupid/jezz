const MAX_WEIGHTS: usize = 65_536;
const BPS_DENOMINATOR: i128 = 10_000;

/// Basis-point fee tiers for gross-to-net fee deduction.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    /// 35 basis points (0.35%).
    Retail,
    /// 20 basis points (0.20%).
    Plus,
    /// 10 basis points (0.10%).
    Prime,
    /// 3 basis points (0.03%).
    Sovereign,
    /// 0 basis points (0.00%).
    Internal,
}

/// Exact integer result of a basis-point fee deduction and pro-rata split.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    /// Fee deducted in cents: `(gross_cents * bps) / 10_000`.
    pub fee_cents: i128,
    /// Net amount remaining after fee deduction: `gross_cents - fee_cents`.
    pub net_cents: i128,
    /// Pro-rata shares in cents summing to `net_cents`.
    pub shares_cents: Vec<i128>,
}

/// Domain errors returned by basis-point fee deduction and pro-rata allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    /// `gross_cents` was negative.
    NegativeGrossAmount(i128),
    /// `weights` slice was empty.
    EmptyWeights,
    /// `weights` slice exceeded the maximum allowed length.
    TooManyWeights(usize),
    /// A weight entry was zero or negative.
    NonPositiveWeight(i128),
    /// Total weight divisor was zero.
    DivisionByZero,
    /// Checked integer arithmetic overflowed `i128`.
    ArithmeticOverflow,
}

fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

fn validate_and_sum_weights(weights: &[i128]) -> Result<i128, SplitError> {
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    if weights.len() > MAX_WEIGHTS {
        return Err(SplitError::TooManyWeights(weights.len()));
    }
    let mut total_weight: i128 = 0;
    for &weight in weights {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight(weight));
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

fn compute_pro_rata_shares(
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
    let remainder = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for (idx, share) in shares.iter_mut().enumerate() {
        if (idx as i128) >= remainder {
            break;
        }
        *share = share
            .checked_add(1)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    Ok(shares)
}

/// Deducts a basis-point fee from `gross_cents` and splits the net amount pro-rata across `weights`.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount(gross_cents));
    }
    let total_weight = validate_and_sum_weights(weights)?;
    let bps = tier_bps(tier);
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::DivisionByZero)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let shares_cents = compute_pro_rata_shares(net_cents, weights, total_weight)?;
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
