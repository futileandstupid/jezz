use std::error::Error;
use std::fmt;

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
    const fn bps(self) -> i128 {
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
    NegativeGross,
    EmptyWeights,
    NonPositiveWeight,
    Overflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SplitError::NegativeGross => write!(f, "gross_cents must be non-negative"),
            SplitError::EmptyWeights => write!(f, "weights slice must not be empty"),
            SplitError::NonPositiveWeight => write!(f, "all weights must be strictly positive"),
            SplitError::Overflow => write!(f, "arithmetic overflow during bps split calculation"),
        }
    }
}

impl Error for SplitError {}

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
    for &w in weights {
        if w <= 0 {
            return Err(SplitError::NonPositiveWeight);
        }
    }

    let mut total_weight: i128 = 0;
    for &w in weights {
        total_weight = total_weight.checked_add(w).ok_or(SplitError::Overflow)?;
    }

    let fee_cents = gross_cents
        .checked_mul(tier.bps())
        .ok_or(SplitError::Overflow)?
        / BPS_DENOMINATOR;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::Overflow)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &w in weights {
        let numer = net_cents.checked_mul(w).ok_or(SplitError::Overflow)?;
        let base = numer / total_weight;
        base_sum = base_sum.checked_add(base).ok_or(SplitError::Overflow)?;
        shares_cents.push(base);
    }

    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::Overflow)?;
    for (idx, share) in shares_cents.iter_mut().enumerate() {
        let idx_i128 = i128::try_from(idx).map_err(|_| SplitError::Overflow)?;
        if idx_i128 < rem {
            *share = share.checked_add(1).ok_or(SplitError::Overflow)?;
        }
    }

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
