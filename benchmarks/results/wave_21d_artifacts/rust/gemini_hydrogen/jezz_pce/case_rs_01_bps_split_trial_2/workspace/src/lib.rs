/// Basis-point fee tiers for gross amount deductions.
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

/// Result of deducting a basis-point fee and splitting the net amount pro-rata.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    /// Deducted fee in integer cents.
    pub fee_cents: i128,
    /// Net amount remaining after fee deduction in integer cents.
    pub net_cents: i128,
    /// Pro-rata share allocations in integer cents matching the input weight order.
    pub shares_cents: Vec<i128>,
}

/// Domain errors returned during basis-point fee and split allocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    /// Gross amount was negative.
    NegativeGrossAmount(i128),
    /// Weights slice was empty.
    EmptyWeights,
    /// A weight entry was zero or negative.
    NonPositiveWeight {
        /// Zero-based index of the invalid weight.
        index: usize,
        /// Invalid weight value.
        weight: i128,
    },
    /// Checked i128 arithmetic overflowed.
    ArithmeticOverflow,
}

const BPS_DENOMINATOR: i128 = 10_000;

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
    let mut total_weight: i128 = 0;
    for (index, &weight) in weights.iter().enumerate() {
        if weight <= 0 {
            return Err(SplitError::NonPositiveWeight { index, weight });
        }
        total_weight = total_weight
            .checked_add(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
    }
    if total_weight <= 0 {
        return Err(SplitError::ArithmeticOverflow);
    }
    Ok(total_weight)
}

fn compute_pro_rata_shares(
    net_cents: i128,
    weights: &[i128],
    total_weight: i128,
) -> Result<Vec<i128>, SplitError> {
    if total_weight == 0 {
        return Err(SplitError::ArithmeticOverflow);
    }
    let mut shares = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;
    for &weight in weights {
        let scaled = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = scaled / total_weight;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares.push(base);
    }
    let rem = net_cents
        .checked_sub(base_sum)
        .ok_or(SplitError::ArithmeticOverflow)?;
    for (idx, share) in shares.iter_mut().enumerate() {
        if (idx as i128) < rem {
            *share = share
                .checked_add(1)
                .ok_or(SplitError::ArithmeticOverflow)?;
        }
    }
    Ok(shares)
}

/// Deducts a basis-point fee from `gross_cents` and allocates the net amount pro-rata.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount(gross_cents));
    }
    if weights.is_empty() {
        return Err(SplitError::EmptyWeights);
    }
    let total_weight = sum_positive_weights(weights)?;
    let bps = tier_bps(tier);
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator / BPS_DENOMINATOR;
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
