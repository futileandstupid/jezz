use std::fmt;

/// Basis points denominator (10,000 bps = 100%).
const BPS_DENOMINATOR: i128 = 10_000;

/// Constant lookup table mapping `FeeTier as usize` to its basis-point rate.
const FEE_TIER_BPS: [i128; 5] = [
    35, // FeeTier::Retail
    20, // FeeTier::Plus
    10, // FeeTier::Prime
    3,  // FeeTier::Sovereign
    0,  // FeeTier::Internal
];

/// Fee schedule tiers with deterministic basis-point rates.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
#[repr(usize)]
pub enum FeeTier {
    Retail = 0,
    Plus = 1,
    Prime = 2,
    Sovereign = 3,
    Internal = 4,
}

impl FeeTier {
    /// Returns the exact basis-point fee rate for this tier.
    pub const fn bps(self) -> i128 {
        FEE_TIER_BPS[self as usize]
    }
}

/// Result of allocating a gross cent amount into a fee and pro-rata recipient shares.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SplitAllocation {
    pub fee_cents: i128,
    pub net_cents: i128,
    pub shares_cents: Vec<i128>,
}

/// Errors returned by `allocate_bps_split` on invalid inputs or arithmetic overflow.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SplitError {
    NegativeGrossAmount(i128),
    EmptyWeights,
    NonPositiveWeight { index: usize, weight: i128 },
    ArithmeticOverflow,
}

impl fmt::Display for SplitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SplitError::NegativeGrossAmount(amount) => {
                write!(f, "gross amount must be non-negative, got {amount}")
            }
            SplitError::EmptyWeights => write!(f, "weights slice must not be empty"),
            SplitError::NonPositiveWeight { index, weight } => {
                write!(f, "weight at index {index} must be positive, got {weight}")
            }
            SplitError::ArithmeticOverflow => {
                write!(f, "arithmetic overflow during split calculation")
            }
        }
    }
}

impl std::error::Error for SplitError {}

/// Validates inputs and sums all recipient weights using checked `i128` arithmetic.
fn validate_and_sum_weights(gross_cents: i128, weights: &[i128]) -> Result<i128, SplitError> {
    if gross_cents < 0 {
        return Err(SplitError::NegativeGrossAmount(gross_cents));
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

    Ok(total_weight)
}

/// Computes the exact basis-point fee and net amount after fee deduction.
fn compute_fee_and_net(gross_cents: i128, tier: FeeTier) -> Result<(i128, i128), SplitError> {
    let bps = tier.bps();
    let fee_numerator = gross_cents
        .checked_mul(bps)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let fee_cents = fee_numerator
        .checked_div(BPS_DENOMINATOR)
        .ok_or(SplitError::ArithmeticOverflow)?;
    let net_cents = gross_cents
        .checked_sub(fee_cents)
        .ok_or(SplitError::ArithmeticOverflow)?;

    Ok((fee_cents, net_cents))
}

/// Computes a basis-point platform fee and exact integer pro-rata split across weighted recipients.
pub fn allocate_bps_split(
    gross_cents: i128,
    tier: FeeTier,
    weights: &[i128],
) -> Result<SplitAllocation, SplitError> {
    let total_weight = validate_and_sum_weights(gross_cents, weights)?;
    let (fee_cents, net_cents) = compute_fee_and_net(gross_cents, tier)?;

    let mut shares_cents = Vec::with_capacity(weights.len());
    let mut base_sum: i128 = 0;

    for &weight in weights {
        let numerator = net_cents
            .checked_mul(weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        let base = numerator
            .checked_div(total_weight)
            .ok_or(SplitError::ArithmeticOverflow)?;
        base_sum = base_sum
            .checked_add(base)
            .ok_or(SplitError::ArithmeticOverflow)?;
        shares_cents.push(base);
    }

    let rem = net_cents
        .checked_sub(base_sum)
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
