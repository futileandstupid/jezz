//! Panic-free i128 basis-point fee deduction and pro-rata split contracts.

/// Fee schedule tiers expressed in basis points (1 bps = 0.01%).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    /// 35 basis points.
    Retail,
    /// 20 basis points.
    Plus,
    /// 10 basis points.
    Prime,
    /// 3 basis points.
    Sovereign,
    /// 0 basis points.
    Internal,
}

/// Exact integer allocation produced by a basis-point fee deduction and pro-rata split.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    /// Deducted fee in cents.
    pub fee_cents: i128,
    /// Remaining net amount in cents after fee deduction.
    pub net_cents: i128,
    /// Pro-rata shares in cents summing to `net_cents`.
    pub shares_cents: Vec<i128>,
}

/// Domain errors returned by basis-point split allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    /// Gross amount was negative.
    NegativeGross(i128),
    /// Weights slice was empty.
    EmptyWeights,
    /// A weight entry was zero or negative.
    NonPositiveWeight { index: usize, weight: i128 },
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

fn sum_positive_weights(weights: &[i128]) -> Result<i128, SplitError> {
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

/// Deducts a basis-point fee from `gross_cents` and splits the net amount pro-rata.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGross(gross_cents));
    }
    let total_weight = sum_positive_weights(weights)?;
    if total_weight == 0 {
        return Err(SplitError::ArithmeticOverflow);
    }
    let bps = tier_bps(tier);
    let fee_cents = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?
        / 10_000;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let base = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?
            / total_weight;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
    }
    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let rem_usize = match usize::try_from(rem) {
        Ok(val) => val,
        Err(_err) => return Err(SplitError::ArithmeticOverflow),
    };
    for share in shares_cents.iter_mut().take(rem_usize) {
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
