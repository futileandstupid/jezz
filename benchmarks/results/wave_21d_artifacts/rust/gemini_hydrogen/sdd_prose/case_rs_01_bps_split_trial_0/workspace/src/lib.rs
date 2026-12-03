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

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossCents,
    EmptyWeights,
    NonPositiveWeight,
    Overflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NegativeGrossCents => f.write_str("gross_cents must be non-negative"),
            Self::EmptyWeights => f.write_str("weights slice must not be empty"),
            Self::NonPositiveWeight => f.write_str("all weights must be strictly positive"),
            Self::Overflow => f.write_str("integer arithmetic overflow"),
        }
    }
}

impl core::error::Error for SplitError {}

fn validate_and_sum_weights(gross_cents: i128, weights: &[i128]) -> Result<i128, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossCents);
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }

    let mut total_weight: i128 = 0;
    for &w in weights {
        if w <= 0 {
            return Err(SplitError::NonPositiveWeight);
        }
        total_weight = total_weight.checked_add(w).ok_or(SplitError::Overflow)?;
    }

    Ok(total_weight)
}

fn compute_fee_and_net(gross_cents: i128, tier: FeeTier) -> Result<(i128, i128), SplitError> {
    let bps = tier.bps();
    let fee_cents = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::Overflow)?
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::Overflow)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::Overflow)?;
    Ok((fee_cents, net_cents))
}

fn distribute_pro_rata(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<Vec<i128>, SplitError> {
    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;

    for &w in weights {
        let base = net_cents
            .checked_mul(w)
            .ok_or(SplitError::Overflow)?
            .checked_div(total_weight)
            .ok_or(SplitError::Overflow)?;
        shares_cents.push(base);
        base_sum = base_sum.checked_add(base).ok_or(SplitError::Overflow)?;
    }

    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::Overflow)?;
    let rem_count = usize::try_from(rem).map_err(|_| SplitError::Overflow)?;

    for share in shares_cents.iter_mut().take(rem_count) {
        *share = share.checked_add(1).ok_or(SplitError::Overflow)?;
    }

    Ok(shares_cents)
}

pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    let total_weight = validate_and_sum_weights(gross_cents, weights)?;
    let (fee_cents, net_cents) = compute_fee_and_net(gross_cents, tier)?;
    let shares_cents = distribute_pro_rata(net_cents, weights, total_weight)?;

    Ok(SplitAllocation {
        fee_cents,
        net_cents,
        shares_cents,
    })
}
