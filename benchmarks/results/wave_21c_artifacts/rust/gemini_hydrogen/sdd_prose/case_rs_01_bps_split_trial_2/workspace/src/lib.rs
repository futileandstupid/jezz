/// Basis-point fee tier applied to gross settlement amounts.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FeeTier {
    Retail,    // 35 bps
    Plus,      // 20 bps
    Prime,     // 10 bps
    Sovereign, // 3 bps
    Internal,  // 0 bps
}

impl FeeTier {
    const fn bps(self) -> i128 {
        match self {
            Self::Retail => 35,
            Self::Plus => 20,
            Self::Prime => 10,
            Self::Sovereign => 3,
            Self::Internal => 0,
        }
    }
}

/// Result of an exact basis-point fee deduction and pro-rata cent allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Structured error returned for invalid inputs or integer arithmetic overflow.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGross,
    EmptyWeights,
    NonPositiveWeight,
    ArithmeticOverflow,
}

const BPS_DENOMINATOR: i128 = 10_000;

/// Deducts a basis-point fee based on `tier` and allocates `net_cents` pro-rata
/// across `weights` using exact `i128` arithmetic, distributing any remainder
/// deterministically (+1 cent to prefix indices `0..rem`).
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGross);
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }

    let mut total_weight: i128 = 0;
    for &w in weights {
        if w <= 0 {
            return Err(SplitError::NonPositiveWeight);
        }
        total_weight = total_weight
            .checked_add(w)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }

    let bps = tier.bps();
    let fee_scaled = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_scaled
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut sum_base: i128 = 0;
    for &w in weights {
        let numer = net_cents
            .checked_mul(w)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = numer
            .checked_div(total_weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        sum_base = sum_base
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
    }

    let rem = net_cents
        .checked_sub(sum_base)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;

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
