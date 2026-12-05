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
    NegativeGross,
    EmptyWeights,
    NonPositiveWeight,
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
    if weights.iter().any(|&w| w <= 0) {
        return Err(SplitError::NonPositiveWeight);
    }

    let total_weight = weights
        .iter()
        .try_fold(0_i128, |acc, &w| acc.checked_add(w).ok_or(SplitError::Overflow))?;

    let bps = tier_bps(tier);
    let fee_cents = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::Overflow)?
        / BPS_DENOMINATOR;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::Overflow)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut allocated_sum: i128 = 0;

    for &w in weights {
        let numerator = net_cents.checked_mul(w).ok_or(SplitError::Overflow)?;
        let base = numerator / total_weight;
        shares_cents.push(base);
        allocated_sum = allocated_sum
            .checked_add(base)
            .ok_or(SplitError::Overflow)?;
    }

    let rem = net_cents
        .checked_sub(allocated_sum)
        .ok_or(SplitError::Overflow)?;
    let rem_count = usize::try_from(rem).map_err(|_| SplitError::Overflow)?;

    for share in shares_cents.iter_mut().take(rem_count) {
        *share = share.checked_add(1).ok_or(SplitError::Overflow)?;
    }

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
