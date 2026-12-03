# Design Document: Basis-Point Fee & Pro-Rata Split Allocator (`bps_split`)

## 1. Architecture & Module Layout

The `bps_split` package is organized into two Node-native, `erasableSyntaxOnly`-compliant TypeScript modules:

- **`src/bps_split.ts`**: Pure, stateless financial allocation module exporting `FeeTier`, `SplitAllocation`, and `allocateBpsSplit`. Uses only `bigint` integer arithmetic and a frozen/typed lookup table for fee tier basis points.
- **`tests/bps_split.test.ts`**: Verification suite built on `node:test` and `node:assert/strict`, exercising all five fee tiers, zero-amount edge cases, remainder prefix distribution, large `bigint` values, and all validation error paths.

### Runtime & TypeScript Constraints (`erasableSyntaxOnly`)
- No runtime TypeScript syntax (`enum`, `namespace`, parameter properties, or type assertions that emit runtime code).
- No `any`; all function parameters, return types, and interface properties are explicitly annotated.
- All object and array types in public signatures use `readonly` (`readonly FeeTier`, `readonly bigint[]`, `readonly` properties on `SplitAllocation`).
- `Object.hasOwn` (or explicit own-property check) is used when looking up `tier` in `FEE_TIER_BPS` so prototype keys (e.g., `'toString'`, `'constructor'`) are safely rejected.

---

## 2. Public Types & Function Signatures

Defined in `src/bps_split.ts`:

```ts
export type FeeTier = 'retail' | 'plus' | 'prime' | 'sovereign' | 'internal';

export interface SplitAllocation {
  readonly feeCents: bigint;
  readonly netCents: bigint;
  readonly sharesCents: readonly bigint[];
}

export function allocateBpsSplit(
  grossCents: bigint,
  tier: FeeTier,
  weights: readonly bigint[],
): SplitAllocation;
```

### Internal Constants & Lookup Table

```ts
const BPS_DENOMINATOR = 10_000n;

const FEE_TIER_BPS: Readonly<Record<FeeTier, bigint>> = {
  retail: 35n,
  plus: 20n,
  prime: 10n,
  sovereign: 3n,
  internal: 0n,
};
```

---

## 3. Algorithms & Arithmetic Design

All monetary and weight values are `bigint`. No `number` or floating-point operations are used in any monetary calculation.

### Step 1: Input Validation (Fail-Fast)
1. **Gross amount check (REQ-007):** If `grossCents < 0n`, throw `RangeError`.
2. **Tier lookup check (REQ-001, REQ-010):** Verify `typeof tier === 'string' && Object.hasOwn(FEE_TIER_BPS, tier)`. If false, throw `RangeError`. Otherwise resolve `bps = FEE_TIER_BPS[tier]`.
3. **Weights non-empty check (REQ-008):** If `weights.length === 0`, throw `RangeError`.
4. **Weights positivity & sum (REQ-009):** Iterate `weights` once to validate every `w > 0n` (throwing `RangeError` if `w <= 0n`) while accumulating `totalWeight += w`.

### Step 2: Basis-Point Fee & Net Computation (REQ-002, REQ-003)
- `feeCents = (grossCents * bps) / 10_000n` (exact `bigint` floor/truncating division toward zero; since `grossCents >= 0n` and `bps >= 0n`, truncation equals floor).
- `netCents = grossCents - feeCents`.
- Because `0n <= bps <= 35n < 10_000n`, we always have `0n <= feeCents <= grossCents` and `0n <= netCents <= grossCents`.

### Step 3: Base Pro-Rata Shares (REQ-004)
- Allocate a mutable working array `shares: bigint[]` of length `weights.length`.
- Initialize `distributed = 0n`.
- For each index `i` from `0` to `weights.length - 1`:
  - `const baseShare = (netCents * weights[i]) / totalWeight;`
  - `shares.push(baseShare);`
  - `distributed += baseShare;`

### Step 4: Deterministic Remainder Prefix Distribution (REQ-005)
- Compute `remainder = netCents - distributed`.
- Mathematical bound: for each `i`, `(netCents * weights[i]) % totalWeight < totalWeight`, so `0n <= remainder < BigInt(weights.length)`.
- Because `remainder < BigInt(weights.length)`, `Number(remainder)` is an exact non-negative safe integer within `[0, weights.length - 1]` for any JS array.
- Loop `for (let i = 0; i < Number(remainder); i += 1)` and increment `shares[i] += 1n`.

### Step 5: Conservation Invariant (REQ-006)
- After Step 4:
  - `sum(shares) === distributed + remainder === netCents`.
  - `feeCents + sum(shares) === feeCents + netCents === grossCents`.
- Return `{ feeCents, netCents, sharesCents: shares }`.

### Complexity
- **Time Complexity:** `O(n)` where `n = weights.length` (one validation/sum pass, one base-share pass, and at most `n - 1` remainder increments).
- **Space Complexity:** `O(n)` for the returned `sharesCents` array.

---

## 4. Error Handling Behavior

All invalid inputs fail fast with a descriptive `RangeError` before any allocation is returned:

| Condition | Requirement | Exception Type | Message Semantics |
| --- | --- | --- | --- |
| `grossCents < 0n` | REQ-007 | `RangeError` | Indicates `grossCents` must be non-negative (`>= 0n`). |
| Invalid `tier` (not in `FEE_TIER_BPS` own keys) | REQ-010 | `RangeError` | Indicates `tier` is unsupported and lists/identifies the invalid value. |
| `weights.length === 0` | REQ-008 | `RangeError` | Indicates `weights` must contain at least one element. |
| Any `w <= 0n` in `weights` | REQ-009 | `RangeError` | Indicates all weights must be strictly positive (`> 0n`), optionally noting index. |

---

## 5. Verification Plan (`tests/bps_split.test.ts`)

The `node:test` suite in `tests/bps_split.test.ts` uses `describe` / `it` from `node:test` and `assert` from `node:assert/strict` to verify:

1. **All five `FeeTier` mappings (REQ-001, REQ-002, REQ-003):**
   - `'retail'` (`35n`), `'plus'` (`20n`), `'prime'` (`10n`), `'sovereign'` (`3n`), `'internal'` (`0n`).
2. **Exact splits & remainder prefix distribution (REQ-004, REQ-005, REQ-006):**
   - `10_000n`, `'retail'`, `[1n, 1n, 1n]` -> `feeCents: 35n`, `netCents: 9_965n`, `sharesCents: [3_322n, 3_322n, 3_321n]`.
   - `1_000n`, `'internal'`, `[1n, 2n, 3n]` -> `feeCents: 0n`, `netCents: 1_000n`, `sharesCents: [167n, 334n, 499n]`.
3. **Boundary & truncation behavior:**
   - `grossCents = 0n`, `'prime'`, `[2n, 3n]` -> `feeCents: 0n`, `netCents: 0n`, `sharesCents: [0n, 0n]`.
   - `grossCents = 500n`, `'sovereign'`, `[1n]` -> `feeCents: 0n`, `netCents: 500n`, `sharesCents: [500n]`.
4. **Large `bigint` precision (REQ-006, REQ-012):**
   - `grossCents = 1_000_000_000_000_000_003n`, `'plus'`, `[3n, 5n, 7n]` -> exact `bigint` computation and `feeCents + sum(sharesCents) === grossCents`.
5. **Validation error paths (REQ-007 through REQ-010):**
   - `grossCents = -1n` throws `RangeError`.
   - `weights = []` throws `RangeError`.
   - `weights = [2n, 0n]` and `[2n, -1n]` throw `RangeError`.
   - Invalid `tier` (e.g., `'vip' as FeeTier` and `'toString' as FeeTier`) throws `RangeError`.
