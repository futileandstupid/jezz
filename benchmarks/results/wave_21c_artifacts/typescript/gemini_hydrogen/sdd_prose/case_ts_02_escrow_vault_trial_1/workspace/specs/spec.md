# Specification: Escrow Ledger (`src/escrow.ts`)

## Overview

This specification defines the `src/escrow.ts` module and its `node:test` verification suite (`tests/escrow.test.ts`). The module models an immutable, idempotent escrow ledger using exact `bigint` integer cent arithmetic, targeting Node-native TypeScript (`erasableSyntaxOnly`) with explicit `readonly` interfaces and zero floating-point arithmetic.

---

## Target Paths & Public API Signatures

- **Implementation Module**: `src/escrow.ts`
- **Test Suite**: `tests/escrow.test.ts`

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

### US-1: Open an Escrow Ledger
As a marketplace payment orchestrator, I want to initialize an escrow ledger with a strictly positive `bigint` principal in cents, so that funds are held safely with zero floating-point rounding risk.

### US-2: Release or Refund Held Funds
As an escrow settlement service, I want to release funds to a payee or refund funds to a payer in exact integer cent increments, so that partial and full settlements strictly conserve `principalCents` and automatically close the ledger when `heldCents` reaches `0n`.

### US-3: Freeze and Unfreeze Disputes
As a dispute resolution operator, I want to freeze a funded escrow ledger and later unfreeze it without moving funds, so that releases and refunds are blocked while a dispute is active.

### US-4: Idempotent Event Replay
As an event-driven backend consumer, I want duplicate `eventId` deliveries to return the existing ledger unchanged in any state, so that at-least-once message delivery never double-applies a financial mutation or throws spuriously on replay.

---

## EARS Requirements

### REQ-1: Ledger Initialization (`openEscrow`)
- **REQ-1.1**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return an `EscrowLedger` with `principalCents` equal to the input, `heldCents` equal to `principalCents`, `releasedCents` equal to `0n`, `refundedCents` equal to `0n`, `state` equal to `'funded'`, and `appliedEventIds` equal to `[]`.
- **REQ-1.2**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.

### REQ-2: Idempotent Duplicate Event Handling
- **REQ-2.1**: WHEN `applyEscrowEvent(ledger, event)` is called and `event.eventId` is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`).

### REQ-3: Freeze and Unfreeze Transitions
- **REQ-3.1**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.2**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.3**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state` set to `'frozen'`, all cent balances unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-3.4**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and `ledger.state !== 'funded'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.5**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state` set to `'funded'`, all cent balances unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-3.6**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and `ledger.state !== 'frozen'`, THE SYSTEM SHALL throw a descriptive `Error`.

### REQ-4: Release and Refund Settlements
- **REQ-4.1**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` in `['release', 'refund']` and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.2**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` in `['release', 'refund']` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.3**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `releasedCents` increases by `event.amountCents`, `refundedCents` is unchanged, `event.eventId` is appended to `appliedEventIds`, and `state` becomes `'closed'` if and only if the new `heldCents === 0n` (remaining `'funded'` otherwise).
- **REQ-4.4**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `refundedCents` increases by `event.amountCents`, `releasedCents` is unchanged, `event.eventId` is appended to `appliedEventIds`, and `state` becomes `'closed'` if and only if the new `heldCents === 0n` (remaining `'funded'` otherwise).

### REQ-5: Conservation, Immutability & Type Safety
- **REQ-5.1**: THE SYSTEM SHALL conserve `principalCents` across every valid transition such that `heldCents + releasedCents + refundedCents === principalCents` always holds.
- **REQ-5.2**: THE SYSTEM SHALL NOT mutate the input `ledger` or `ledger.appliedEventIds` array when returning a new `EscrowLedger`.
- **REQ-5.3**: THE SYSTEM SHALL use Node-native TypeScript compatible with `erasableSyntaxOnly` (no `enum`, no parameter properties, no `any`) and exact `bigint` arithmetic.

---

## Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** `principalCents = 10000n`
- **WHEN** `openEscrow(10000n)` is called
- **THEN** it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** `principalCents = 0n` or `principalCents = -500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws an `Error`.

#### Scenario: Partial release followed by partial refund and final release closes escrow
- **GIVEN** a `'funded'` ledger opened with `1000n`
- **WHEN** `applyEscrowEvent` applies `{ eventId: 'e1', action: 'release', amountCents: 400n }`, then `{ eventId: 'e2', action: 'refund', amountCents: 250n }`, then `{ eventId: 'e3', action: 'release', amountCents: 350n }`
- **THEN** after `e1`, `heldCents === 600n`, `releasedCents === 400n`, `state === 'funded'`; after `e2`, `heldCents === 350n`, `refundedCents === 250n`, `state === 'funded'`; after `e3`, `heldCents === 0n`, `releasedCents === 750n`, `refundedCents === 250n`, `state === 'closed'`, and `heldCents + releasedCents + refundedCents === 1000n` at every step.

#### Scenario: Duplicate eventId is idempotent in funded, frozen, and closed states
- **GIVEN** a ledger whose `appliedEventIds` contains `'e1'` (whether `state` is `'funded'`, `'frozen'`, or `'closed'`)
- **WHEN** `applyEscrowEvent` is called again with `{ eventId: 'e1', ... }`
- **THEN** it returns the exact `ledger` unchanged without throwing or modifying balances or `appliedEventIds`.

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `'funded'` ledger with `heldCents = 500n`
- **WHEN** `{ eventId: 'f1', action: 'freeze', amountCents: 0n }` is applied, followed by `{ eventId: 'u1', action: 'unfreeze', amountCents: 0n }`
- **THEN** after `f1`, `state === 'frozen'` and balances are unchanged; after `u1`, `state === 'funded'` and `appliedEventIds` contains `'f1'` and `'u1'`.

#### Scenario: Reject freeze or unfreeze with non-zero amountCents
- **GIVEN** a `'funded'` or `'frozen'` ledger
- **WHEN** `applyEscrowEvent` is called with `action: 'freeze'` or `'unfreeze'` and `amountCents: 1n` (or `-1n`)
- **THEN** it throws an `Error`.

#### Scenario: Reject release or refund while frozen or closed
- **GIVEN** a ledger in `'frozen'` or `'closed'` state
- **WHEN** `applyEscrowEvent` is called with a new `eventId` and `action: 'release'` or `'refund'`
- **THEN** it throws an `Error`.

#### Scenario: Reject release or refund with out-of-range amountCents
- **GIVEN** a `'funded'` ledger with `heldCents = 500n`
- **WHEN** `applyEscrowEvent` is called with `action: 'release'` or `'refund'` and `amountCents: 0n`, `-10n`, or `501n`
- **THEN** it throws an `Error`.
