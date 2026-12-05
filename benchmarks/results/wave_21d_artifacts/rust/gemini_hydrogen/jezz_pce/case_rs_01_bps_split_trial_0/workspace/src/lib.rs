/// Fee tier determining the basis-point fee rate applied to gross cents.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    /// Retail tier (35 bps).
    Retail,
    /// Plus tier (20 bps).
    Plus,
    /// Prime tier (10 bps).
    Prime,
    /// Sovereign tier (3 bps).
    Sovereign,
    /// Internal tier (0 bps).
    Internal,
}

/// Result of deducting a basis-point fee and splitting net cents pro-rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    /// Fee deducted in cents.
    pub fee_cents: i128,
    /// Net cents remaining after fee deduction.
    pub net_cents: i128,
    /// Pro-rata shares in cents summing to `net_cents`.
    pub shares_cents: Vec<i128>,
}

/// Domain errors for basis-point fee deduction and pro-rata splitting.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    /// Gross amount was negative.
    NegativeGrossCents(i128),
    /// Weights slice was empty.
    EmptyWeights,
    /// A weight at `index` was zero or negative.
    NonPositiveWeight { index: usize, weight: i128 },
    /// Arithmetic overflow occurred during fee or split calculation.
    Overflow,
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

fn sum_positive_weights(weights: &[i128]) -> Result<i128, SplitError> {
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    let mut total_weight: i128 = 0;
    for (index, &weight) in weights.iter().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        total_weight = total_weight.checked_add(weight).ok_or(SplitError::Overflow)?;
    }
    Ok(total_weight)
}

/// Deduct a basis-point fee from `gross_cents` and split net cents pro-rata across `weights`.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents(gross_cents));
    }
    let total_weight = sum_positive_weights(weights)?;
    if total_weight == 0 {
        return Err(SplitError::Overflow);
    }
    let bps = tier_bps(tier);
    let fee_cents = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::Overflow)?
        / 10_000;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::Overflow)?;
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let weighted = net_cents.checked_mul(weight).ok_or(SplitError::Overflow)?;
        let base = weighted / total_weight;
        base_sum = base_sum.checked_add(base).ok_or(SplitError::Overflow)?;
        shares_cents.push(base);
    }
    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::Overflow)?;
    for (idx, share) in shares_cents.iter_mut().enumerate() {
        if (idx as i128) >= rem {
            break;
        }
        *share = share.checked_add(1).ok_or(SplitError::Overflow)?;
    }
    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
