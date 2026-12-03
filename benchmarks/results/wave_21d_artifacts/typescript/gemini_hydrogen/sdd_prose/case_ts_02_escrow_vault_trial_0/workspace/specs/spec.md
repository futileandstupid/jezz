# Specification: Escrow Ledger (`src/escrow.ts`)

## Overview

This specification defines a deterministic, immutable, exact-integer (`bigint`) escrow ledger module in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts`, accompanied by a `node:test` verification suite at `tests/escrow.test.ts`.

All monetary values are represented in integer cents as `bigint` to guarantee strict conservation of principal without floating-point rounding errors.

---

## Public API & Type Signatures

Module: `src/escrow.ts` (tested by `tests/escrow.test.ts`)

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

## Persona User Stories

1. **Escrow Opening**
   As a **marketplace payment orchestrator**, I want to open an escrow ledger with a strictly positive `bigint` principal in cents, so that funds are safely initialized in a `funded` state with zero released or refunded amounts.

2. **Partial & Full Releases / Refunds**
   As a **settlement service**, I want to apply `release` and `refund` events against a `funded` escrow, so that held funds can be disbursed to the payee or returned to the payer while conserving the total principal.

3. **Dispute Freeze & Unfreeze**
   As a **risk and compliance operator**, I want to `freeze` a `funded` escrow and later `unfreeze` it back to `funded`, so that disbursements are blocked during a dispute without altering held balances.

4. **Idempotent Event Processing**
   As a **distributed message consumer**, I want duplicate `eventId` deliveries to return the existing ledger unchanged in any state, so that at-least-once event delivery never double-counts funds or triggers spurious errors.

5. **Immutable Auditability & Type Safety**
   As a **platform engineer**, I want `EscrowLedger` and `EscrowEvent` to be `readonly` structures using `erasableSyntaxOnly` TypeScript and `node:test` suites, so that state transitions are pure, predictable, and safe.

---

## Requirements (EARS Format)

### REQ-1: Opening an Escrow
- **REQ-1.1**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return an `EscrowLedger` with `principalCents`, `heldCents === principalCents`, `releasedCents === 0n`, `refundedCents === 0n`, `state === 'funded'`, and `appliedEventIds === []`.
- **REQ-1.2**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`).

### REQ-2: Idempotent Duplicate Event Handling
- **REQ-2.1**: WHEN `applyEscrowEvent(ledger, event)` is called with an `event.eventId` already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of whether `ledger.state` is `'funded'`, `'frozen'`, or `'closed'`.

### REQ-3: Freeze & Unfreeze Transitions
- **REQ-3.1**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'freeze'` or `action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.2**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'freeze'`, `amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state === 'frozen'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-3.3**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'freeze'` and `ledger.state !== 'funded'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.4**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'unfreeze'`, `amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state === 'funded'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-3.5**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'unfreeze'` and `ledger.state !== 'frozen'`, THE SYSTEM SHALL throw a descriptive `Error`.

### REQ-4: Release & Refund Transitions
- **REQ-4.1**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'release'` or `action === 'refund'` and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.2**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'release'` or `action === 'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.3**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `releasedCents` increases by `event.amountCents`, `refundedCents` is unchanged, `event.eventId` is appended to `appliedEventIds`, and `state` is `'closed'` iff the new `heldCents === 0n` (otherwise `'funded'`).
- **REQ-4.4**: WHEN `applyEscrowEvent(ledger, event)` is called with `action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `refundedCents` increases by `event.amountCents`, `releasedCents` is unchanged, `event.eventId` is appended to `appliedEventIds`, and `state` is `'closed'` iff the new `heldCents === 0n` (otherwise `'funded'`).

### REQ-5: Principal Conservation & Immutability
- **REQ-5.1**: THE SYSTEM SHALL strictly conserve `principalCents` across every valid operation such that `heldCents + releasedCents + refundedCents === principalCents`.
- **REQ-5.2**: THE SYSTEM SHALL NOT mutate the input `ledger` or `ledger.appliedEventIds` when returning an updated `EscrowLedger`.

---

## Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
GIVEN a positive principal of `10_000n` cents
WHEN `openEscrow(10_000n)` is called
THEN it returns a `funded` `EscrowLedger` with `principalCents === 10_000n`, `heldCents === 10_000n`, `releasedCents === 0n`, `refundedCents === 0n`, and `appliedEventIds` empty

#### Scenario: Reject non-positive principal on open
GIVEN a principal of `0n` or `-500n` cents
WHEN `openEscrow(principalCents)` is called
THEN it throws an `Error` describing the invalid principal

#### Scenario: Partial release followed by remaining refund closes escrow
GIVEN a `funded` ledger with `principalCents === 10_000n`
WHEN a `release` event of `4_000n` (`evt-1`) is applied followed by a `refund` event of `6_000n` (`evt-2`)
THEN after `evt-1`, `heldCents === 6_000n`, `releasedCents === 4_000n`, `refundedCents === 0n`, and `state === 'funded'`
AND after `evt-2`, `heldCents === 0n`, `releasedCents === 4_000n`, `refundedCents === 6_000n`, `state === 'closed'`, and `appliedEventIds` is `['evt-1', 'evt-2']`
AND `heldCents + releasedCents + refundedCents === principalCents`

#### Scenario: Duplicate eventId is idempotent in any state
GIVEN a ledger in `'funded'`, `'frozen'`, or `'closed'` state that already has `'evt-1'` in `appliedEventIds`
WHEN `applyEscrowEvent` is called again with `eventId: 'evt-1'`
THEN it returns the exact `ledger` unchanged without throwing or modifying balances

#### Scenario: Freeze and unfreeze require zero amount and valid states
GIVEN a `funded` ledger
WHEN a `freeze` event with `amountCents: 0n` is applied
THEN `state` becomes `'frozen'` with balances unchanged
AND a subsequent `release` or `refund` throws an `Error`
AND a subsequent `unfreeze` with `amountCents: 0n` restores `state` to `'funded'`
AND a `freeze` or `unfreeze` with `amountCents !== 0n` throws an `Error`

#### Scenario: Release or refund with out-of-bounds amount or closed state throws
GIVEN a `funded` ledger with `heldCents === 5_000n` or a `closed` ledger
WHEN a `release` or `refund` is attempted with `amountCents <= 0n`, `amountCents > heldCents`, or on the `closed` ledger
THEN `applyEscrowEvent` throws an `Error` and leaves the original `ledger` untouched
