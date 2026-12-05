# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines a deterministic, immutable, integer-cent (`bigint`) escrow state machine and ledger module at `src/escrow.ts`, accompanied by a `node:test` verification suite at `tests/escrow.test.ts`. All monetary values are represented in exact integer cents using `bigint` so that `principalCents` is strictly conserved across all valid transitions (`heldCents + releasedCents + refundedCents === principalCents`). The implementation targets Node-native TypeScript (`erasableSyntaxOnly`) with explicit `readonly` interfaces, explicit parameter and return type annotations, and no `any`.

---

## 2. Public Module & Type Signatures

Module: `src/escrow.ts`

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

Test Suite: `tests/escrow.test.ts` (authored using `node:test` and `node:assert/strict`).

---

## 3. User Stories

### Story 1: Opening an Escrow Ledger
As a **payment platform engineer**, I want to open an escrow ledger with a strictly positive `bigint` principal in cents, so that funds are safely initialized in the `'funded'` state with exact integer accounting.

### Story 2: Releasing and Refunding Held Funds
As an **escrow settlement service**, I want to apply partial or full `'release'` and `'refund'` events to a `'funded'` ledger, so that held cents are accurately disbursed while conserving `principalCents` and automatically closing the escrow when `heldCents` reaches `0n`.

### Story 3: Freezing and Unfreezing an Escrow
As a **compliance and risk operator**, I want to `'freeze'` a `'funded'` escrow and later `'unfreeze'` it back to `'funded'` using zero-amount events, so that disbursements are blocked during disputes without altering balances.

### Story 4: Idempotent Event Replay
As a **distributed message consumer**, I want duplicate `eventId` deliveries to return the `EscrowLedger` unchanged in any state, so that at-least-once event delivery never double-counts disbursements or causes spurious errors.

---

## 4. EARS Requirements

### Opening & Conservation Invariant
- **REQ-001**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error` and refuse to create an `EscrowLedger`.
- **REQ-002**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
- **REQ-003**: WHILE an `EscrowLedger` exists in any state, THE SYSTEM SHALL conserve `principalCents` such that `heldCents + releasedCents + refundedCents === principalCents` and `heldCents >= 0n`, `releasedCents >= 0n`, `refundedCents >= 0n`.

### Idempotency
- **REQ-004**: WHEN `applyEscrowEvent(ledger, event)` is called with an `event.eventId` that is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`).

### Freeze & Unfreeze Transitions
- **REQ-005**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` or `event.action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-006**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, all cent balances unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-007**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and `ledger.state !== 'funded'` (i.e., `'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-008**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, all cent balances unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-009**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and `ledger.state !== 'frozen'` (i.e., `'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

### Release & Refund Transitions
- **REQ-010**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` or `event.action === 'refund'` and `ledger.state !== 'funded'` (i.e., `'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-011**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` or `event.action === 'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-012**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `releasedCents: ledger.releasedCents + event.amountCents`, `refundedCents: ledger.refundedCents`, `event.eventId` appended to `appliedEventIds`, and `state: 'closed'` if and only if the resulting `heldCents === 0n` (otherwise `'funded'`).
- **REQ-013**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `refundedCents: ledger.refundedCents + event.amountCents`, `releasedCents: ledger.releasedCents`, `event.eventId` appended to `appliedEventIds`, and `state: 'closed'` if and only if the resulting `heldCents === 0n` (otherwise `'funded'`).

### Immutability & Type Safety
- **REQ-014**: WHEN `applyEscrowEvent(ledger, event)` returns a new `EscrowLedger`, THE SYSTEM SHALL NOT mutate the input `ledger` or its `appliedEventIds` array.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a positive integer cent amount `10000n`
- **WHEN** `openEscrow(10000n)` is called
- **THEN** it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`

#### Scenario: Reject opening escrow with zero or negative principal
- **GIVEN** `principalCents` equal to `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws a descriptive `Error`

#### Scenario: Partial release followed by remaining refund closes escrow and conserves principal
- **GIVEN** a funded escrow opened with `1000n`
- **WHEN** a `'release'` event `{ eventId: 'e1', action: 'release', amountCents: 400n }` is applied, followed by a `'refund'` event `{ eventId: 'e2', action: 'refund', amountCents: 600n }`
- **THEN** after `'e1'`, `heldCents` is `600n`, `releasedCents` is `400n`, `refundedCents` is `0n`, and `state` is `'funded'`
- **AND** after `'e2'`, `heldCents` is `0n`, `releasedCents` is `400n`, `refundedCents` is `600n`, `state` is `'closed'`, `appliedEventIds` is `['e1', 'e2']`, and `heldCents + releasedCents + refundedCents === 1000n`

#### Scenario: Freeze blocks release/refund until unfrozen
- **GIVEN** a funded escrow opened with `500n`
- **WHEN** `{ eventId: 'f1', action: 'freeze', amountCents: 0n }` is applied
- **THEN** `state` becomes `'frozen'`
- **AND** applying `'release'` or `'refund'` while `'frozen'` throws an `Error`
- **AND** applying `{ eventId: 'u1', action: 'unfreeze', amountCents: 0n }` restores `state` to `'funded'`
- **AND** applying `{ eventId: 'r1', action: 'release', amountCents: 500n }` then succeeds and sets `state` to `'closed'`

#### Scenario: Freeze or unfreeze with non-zero amount throws
- **GIVEN** a funded or frozen escrow
- **WHEN** a `'freeze'` or `'unfreeze'` event is applied with `amountCents: 100n` (or `-1n`)
- **THEN** `applyEscrowEvent` throws a descriptive `Error`

#### Scenario: Release or refund with out-of-range amount throws
- **GIVEN** a funded escrow with `heldCents: 500n`
- **WHEN** a `'release'` or `'refund'` event is applied with `amountCents: 0n`, `-10n`, or `501n`
- **THEN** `applyEscrowEvent` throws a descriptive `Error`

#### Scenario: Release or refund on closed escrow throws
- **GIVEN** a `'closed'` escrow where `heldCents === 0n`
- **WHEN** a new `'release'` or `'refund'` event with a fresh `eventId` is applied
- **THEN** `applyEscrowEvent` throws a descriptive `Error`

#### Scenario: Duplicate eventId returns ledger unchanged in any state
- **GIVEN** an escrow ledger in `'funded'`, `'frozen'`, or `'closed'` state that has already applied `eventId: 'e1'`
- **WHEN** `applyEscrowEvent` is called again with `eventId: 'e1'`
- **THEN** it returns the `ledger` unchanged without throwing and without modifying balances, `state`, or `appliedEventIds`
