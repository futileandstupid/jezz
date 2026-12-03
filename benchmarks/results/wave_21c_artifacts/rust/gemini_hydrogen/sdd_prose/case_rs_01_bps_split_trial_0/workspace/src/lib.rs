const BPS_DENOMINATOR: i128 = 10_000;

/// Basis-point fee tier.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, // 3 bps
    Internal,  // 0 bps
}

/// Result of deducting a basis-point fee and splitting the net cents pro-rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Explicit error variants for invalid inputs or checked arithmetic overflow.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents,
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

const fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

/// Deducts a basis-point fee from `gross_cents` and distributes `net_cents`
/// across `weights` using exact `i128` arithmetic and `+1` cent prefix remainder.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents);
    }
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

    let bps = tier_bps(tier);
    let fee_scaled = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_scaled / BPS_DENOMINATOR;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut allocated_sum: i128 = 0;
    for &weight in weights {
        let numerator = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = numerator / total_weight;
        allocated_sum = allocated_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
    }

    let rem = net_cents
        .checked_sub(allocated_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;
    if rem_count > shares_cents.len() {
        return Err(SplitError::ArithmeticOverflow);
    }

    for share in shares_cents.iter_mut().take(rem_count) {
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
