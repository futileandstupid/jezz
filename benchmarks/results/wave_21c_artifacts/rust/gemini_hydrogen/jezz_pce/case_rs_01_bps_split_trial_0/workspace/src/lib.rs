//! Basis-point fee deduction and pro-rata split contracts.

/// Fee tier determining the basis-point deduction rate.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    /// Retail tier: 35 bps.
    Retail,
    /// Plus tier: 20 bps.
    Plus,
    /// Prime tier: 10 bps.
    Prime,
    /// Sovereign tier: 3 bps.
    Sovereign,
    /// Internal tier: 0 bps.
    Internal,
}

/// Result of deducting a basis-point fee and allocating net cents pro rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    /// Deducted fee in cents.
    pub fee_cents: i128,
    /// Remaining net amount in cents after fee deduction.
    pub net_cents: i128,
    /// Pro-rata shares in cents summing to `net_cents`.
    pub shares_cents: Vec<i128>,
}

/// Domain errors returned during basis-point split allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    /// Gross amount in cents was negative.
    NegativeGrossCents(i128),
    /// Weights slice was empty.
    EmptyWeights,
    /// A weight entry was zero or negative.
    NonPositiveWeight { index: usize, weight: i128 },
    /// Integer arithmetic overflowed `i128` bounds.
    ArithmeticOverflow,
    /// Attempted division by zero.
    DivisionByZero,
}

fn fee_bps(tier: FeeTier) -> i128 {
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

/// Deducts the basis-point fee for `tier` from `gross_cents` and splits `net_cents` pro rata.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents(gross_cents));
    }
    let weight_sum = validate_and_sum_weights(weights)?;
    if weight_sum == 0 {
        return Err(SplitError::DivisionByZero);
    }
    let bps = fee_bps(tier);
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator / 10_000;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let weighted = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = weighted
            .checked_div(weight_sum)
            .ok_or(SplitError::DivisionByZero)?;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
    }
    let mut remaining = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for share in &mut shares_cents {
        if remaining <= 0 {
            break;
        }
        *share = share
            .checked_add(1)
            .ok_or(SplitError::ArithmeticOverflow)?;
        remaining -= 1;
    }
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
