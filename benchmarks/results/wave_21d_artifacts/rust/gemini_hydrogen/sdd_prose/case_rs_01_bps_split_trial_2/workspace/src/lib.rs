use core::fmt;

const BPS_DENOMINATOR: i128 = 10_000;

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
    NegativeGrossAmount,
    EmptyWeights,
    NonPositiveWeight,
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossAmount => f.write_str("gross amount must be non-negative"),
            Self::EmptyWeights => f.write_str("weights slice must not be empty"),
            Self::NonPositiveWeight => f.write_str("all weights must be strictly positive"),
            Self::ArithmeticOverflow => f.write_str("arithmetic overflow during split calculation"),
        }
    }
}

impl std::error::Error for SplitError {}

const fn tier_bps(tier: FeeTier) -> i128 {
    match tier {
        FeeTier::Retail => 35,
        FeeTier::Plus => 20,
        FeeTier::Prime => 10,
        FeeTier::Sovereign => 3,
        FeeTier::Internal => 0,
    }
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount);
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

    let bps = tier_bps(tier);
    let fee_cents = gross_cents
        .checked_mul(bps)
        .and_then(|v| v.checked_div(BPS_DENOMINATOR))
        .ok_or(SplitError::ArithmeticOverflow)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &w in weights {
        let base_share = net_cents
            .checked_mul(w)
            .and_then(|v| v.checked_div(total_weight))
            .ok_or(SplitError::ArithmeticOverflow)?;
        base_sum = base_sum
            .checked_add(base_share)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base_share);
    }

    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    if rem > 0 {
        let rem_count = usize::try_from(rem).map_err(|_| SplitError::ArithmeticOverflow)?;
        for share in shares_cents.iter_mut().take(rem_count) {
            *share = share
                .checked_add(1)
                .ok_or(SplitError::ArithmeticOverflow)?;
        }
    }

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
