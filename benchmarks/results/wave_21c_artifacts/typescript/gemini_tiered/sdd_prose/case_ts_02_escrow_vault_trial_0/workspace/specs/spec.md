# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines an immutable, deterministic, integer-exact escrow ledger module in Node-native TypeScript (`src/escrow.ts`) and its accompanying `node:test` verification suite (`tests/escrow.test.ts`). The module manages escrow lifecycle states (`funded`, `frozen`, `closed`), enforces exact `bigint` cent conservation across releases and refunds, supports freeze/unfreeze holds, and guarantees idempotent event application by `eventId`.

---

## 2. Public Module & API Contract

- **Implementation Module**: `src/escrow.ts`
- **Test Module**: `tests/escrow.test.ts`
- **TypeScript Mode**: Node-native TypeScript with `erasableSyntaxOnly` (no `enum`, no `any`, explicit parameter and return types, `readonly` interfaces).

### Exact Exported Signatures

```ts
export type EscrowState = 'funded' | 'frozen' | 'closed';

export type ActionKind = 'release' | 'refund' | 'freeze' | 'unfreeze';

export interface EscrowEvent {
  readonly eventId: string;
  readonly action: ActionKind;
  readonly amountCents: bigint;
}

export interface EscrowLedger {
  readonly principalCents: bigint;
  readonly heldCents: bigint;
  readonly releasedCents: bigint;
  readonly refundedCents: bigint;
  readonly state: EscrowState;
  readonly appliedEventIds: readonly string[];
}

export function openEscrow(principalCents: bigint): EscrowLedger;

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger;
```

---

## 3. User Stories

### US-1: Open a Funded Escrow
**As a** marketplace platform operator,  
**I want** to open a new escrow ledger with a strictly positive `bigint` principal in cents,  
**so that** buyer funds are tracked accurately from inception without floating-point rounding errors.

### US-2: Release or Refund Funds with Strict Conservation
**As a** settlement service,  
**I want** to apply partial or full `release` and `refund` events against a funded escrow,  
**so that** payouts and buyer refunds never exceed held funds, `principalCents` is strictly conserved, and the escrow closes automatically once `heldCents` reaches `0n`.

### US-3: Freeze and Unfreeze Disputed Escrows
**As a** compliance and dispute agent,  
**I want** to `freeze` a funded escrow and later `unfreeze` it back to `funded` with zero-cent control events,  
**so that** disbursements are blocked during an active dispute and resumed cleanly once resolved.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,  
**I want** duplicate `eventId` deliveries to return the current `EscrowLedger` unchanged regardless of whether the escrow is `funded`, `frozen`, or `closed`,  
**so that** at-least-once message delivery never double-spends funds or raises spurious errors.

---

## 4. Requirements (EARS)

### 4.1 Escrow Initialization (`openEscrow`)
- **REQ-1.1**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
- **REQ-1.2**: IF `principalCents <= 0n`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) rejecting non-positive principal amounts.

### 4.2 Idempotency (`applyEscrowEvent`)
- **REQ-2.1**: WHEN `applyEscrowEvent(ledger, event)` is called and `ledger.appliedEventIds` already contains `event.eventId`, THE SYSTEM SHALL return `ledger` unchanged in any `EscrowState` (`'funded'`, `'frozen'`, or `'closed'`) without mutating state or throwing state/amount errors.
- **REQ-2.2**: WHEN a non-duplicate event is successfully applied, THE SYSTEM SHALL append `event.eventId` to a new `appliedEventIds` array without mutating `ledger.appliedEventIds`.

### 4.3 Freeze and Unfreeze Transitions
- **REQ-3.1**: WHEN `event.action` is `'freeze'` or `'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) requiring `amountCents === 0n`.
- **REQ-3.2**: WHEN `event.action` is `'freeze'` with `event.amountCents === 0n` and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, unchanged cent balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-3.3**: IF `event.action` is `'freeze'` and `ledger.state` is `'frozen'` or `'closed'`, THEN THE SYSTEM SHALL throw a descriptive `Error` rejecting the invalid state transition.
- **REQ-3.4**: WHEN `event.action` is `'unfreeze'` with `event.amountCents === 0n` and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, unchanged cent balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-3.5**: IF `event.action` is `'unfreeze'` and `ledger.state` is `'funded'` or `'closed'`, THEN THE SYSTEM SHALL throw a descriptive `Error` rejecting the invalid state transition.

### 4.4 Release and Refund Transitions
- **REQ-4.1**: IF `event.action` is `'release'` or `'refund'` and `ledger.state` is `'frozen'` or `'closed'`, THEN THE SYSTEM SHALL throw a descriptive `Error` requiring `'funded'` state.
- **REQ-4.2**: IF `event.action` is `'release'` or `'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THEN THE SYSTEM SHALL throw a descriptive `RangeError` (or `Error`) enforcing `1n <= amountCents <= heldCents`.
- **REQ-4.3**: WHEN `event.action` is `'release'` in `'funded'` state with `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `releasedCents: ledger.releasedCents + event.amountCents`, `refundedCents: ledger.refundedCents`, `state: newHeldCents === 0n ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.
- **REQ-4.4**: WHEN `event.action` is `'refund'` in `'funded'` state with `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `refundedCents: ledger.refundedCents + event.amountCents`, `releasedCents: ledger.releasedCents`, `state: newHeldCents === 0n ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.

### 4.5 Accounting Conservation, Immutability, & Governance
- **REQ-5.1**: THE SYSTEM SHALL strictly conserve principal cents across every returned `EscrowLedger` such that `heldCents + releasedCents + refundedCents === principalCents` using exact `bigint` arithmetic with zero floating-point operations.
- **REQ-5.2**: THE SYSTEM SHALL set `state === 'closed'` if and only if `heldCents === 0n`.
- **REQ-5.3**: THE SYSTEM SHALL NOT mutate input `ledger` or `event` objects.
- **REQ-5.4**: THE SYSTEM SHALL dispatch `ActionKind` handlers via a typed lookup table (`Record<ActionKind, ...>`) rather than a long conditional chain, and SHALL compile cleanly under Node-native TypeScript (`erasableSyntaxOnly`) with no `any`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a positive principal amount `10_000n`
- **WHEN** `openEscrow(10_000n)` is called
- **THEN** it returns `{ principalCents: 10_000n, heldCents: 10_000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`.

#### Scenario: Reject opening escrow with zero or negative principal
- **GIVEN** a non-positive principal amount `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws a descriptive `Error`.

#### Scenario: Partial release followed by partial refund closes escrow at zero held
- **GIVEN** a funded escrow opened with `1_000n`
- **WHEN** `{ eventId: 'e1', action: 'release', amountCents: 600n }` is applied, followed by `{ eventId: 'e2', action: 'refund', amountCents: 400n }`
- **THEN** after `e1`, `heldCents === 400n`, `releasedCents === 600n`, `refundedCents === 0n`, and `state === 'funded'`;
- **AND** after `e2`, `heldCents === 0n`, `releasedCents === 600n`, `refundedCents === 400n`, `state === 'closed'`, `appliedEventIds` equals `['e1', 'e2']`, and `heldCents + releasedCents + refundedCents === principalCents`.

#### Scenario: Release or refund rejects out-of-bounds amounts
- **GIVEN** a funded escrow with `heldCents === 500n`
- **WHEN** `applyEscrowEvent` is called with `action: 'release'` or `'refund'` and `amountCents` of `0n`, `-1n`, or `501n`
- **THEN** it throws a descriptive `Error` and leaves the original ledger unmodified.

#### Scenario: Freeze and unfreeze funded escrow with zero amount
- **GIVEN** a funded escrow with `heldCents === 1_000n`
- **WHEN** `{ eventId: 'f1', action: 'freeze', amountCents: 0n }` is applied, followed by `{ eventId: 'u1', action: 'unfreeze', amountCents: 0n }`
- **THEN** after `f1`, `state === 'frozen'` and balances are unchanged;
- **AND** after `u1`, `state === 'funded'`, balances are unchanged, and `appliedEventIds` equals `['f1', 'u1']`.

#### Scenario: Freeze or unfreeze rejects non-zero amount
- **GIVEN** a funded or frozen escrow
- **WHEN** `applyEscrowEvent` is called with `action: 'freeze'` or `'unfreeze'` and `amountCents: 1n` (or `-1n`)
- **THEN** it throws a descriptive `Error`.

#### Scenario: Release and refund throw when escrow is frozen or closed
- **GIVEN** an escrow in `'frozen'` state or `'closed'` state
- **WHEN** `applyEscrowEvent` is called with a new `eventId` and `action: 'release'` or `'refund'`
- **THEN** it throws a descriptive `Error`.

#### Scenario: Invalid freeze/unfreeze state transitions throw
- **GIVEN** an escrow in `'frozen'` state (for `'freeze'`), `'funded'` state (for `'unfreeze'`), or `'closed'` state (for either)
- **WHEN** `applyEscrowEvent` is called with a new `eventId` and `amountCents: 0n`
- **THEN** it throws a descriptive `Error`.

#### Scenario: Duplicate eventId returns ledger unchanged in any state
- **GIVEN** an escrow ledger that has already applied `'e1'` and is currently in `'funded'`, `'frozen'`, or `'closed'` state
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'e1', action: 'release', amountCents: 999_999n })` is called
- **THEN** it returns `ledger` unchanged without throwing or altering balances, `state`, or `appliedEventIds`.

#### Scenario: Input ledger immutability
- **GIVEN** an existing `EscrowLedger` instance
- **WHEN** `applyEscrowEvent` succeeds with a new event
- **THEN** the returned ledger is a new object and the original `ledger` and its `appliedEventIds` array remain completely unmodified.
