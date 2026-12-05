# Escrow Ledger Specification (`spec.md`)

## 1. Overview

This specification defines an immutable, idempotent, exact-arithmetic escrow ledger module in Node-native TypeScript (`src/escrow.ts`) together with its unit test suite (`tests/escrow.test.ts`). The module tracks funds held in escrow using `bigint` cent amounts, enforces state transitions across `'funded'`, `'frozen'`, and `'closed'` states, deduplicates replayed events by `eventId`, and strictly conserves `principalCents` across all operations.

---

## 2. Public API Contract

### 2.1 Module Paths

- Implementation: `src/escrow.ts`
- Unit Tests (`node:test`): `tests/escrow.test.ts`

### 2.2 Exported Types, Interfaces, and Functions (`src/escrow.ts`)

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

## 3. Core Invariants & Engineering Constraints

1. **Exact Integer Arithmetic**: All monetary values (`principalCents`, `heldCents`, `releasedCents`, `refundedCents`, `amountCents`) SHALL use `bigint` exclusively; floating-point arithmetic (`number`) SHALL NOT be used for monetary calculations.
2. **Conservation of Principal**: For every valid `EscrowLedger`, the invariant `heldCents + releasedCents + refundedCents === principalCents` SHALL hold, with `principalCents > 0n`, `heldCents >= 0n`, `releasedCents >= 0n`, and `refundedCents >= 0n`.
3. **Closed State Bijection**: `state === 'closed'` SHALL hold if and only if `heldCents === 0n`.
4. **Immutability**: `applyEscrowEvent` SHALL NOT mutate the input `ledger` or its `appliedEventIds` array.
5. **Type Safety & Runtime Target**: Code SHALL target Node-native TypeScript (`erasableSyntaxOnly`), explicitly annotate all parameters, return types, and `readonly` interface properties, and forbid `any`.
6. **Clean Dispatch**: Action handling SHALL use a cohesive lookup table keyed by `ActionKind` rather than a long `if`/`else if` chain.
7. **Verification**: Unit tests in `tests/escrow.test.ts` SHALL use `node:test` and `node:assert/strict` covering all normal flows, state transitions, idempotency, immutability, conservation invariants, and error paths.

---

## 4. Persona User Stories

### US-1: Open an Escrow Ledger
**As a** marketplace payment operator,  
**I want** to open a new escrow ledger with a strictly positive `bigint` principal in cents,  
**so that** buyer funds are safely recorded in a `'funded'` state before any disbursement or dispute action occurs.

### US-2: Release or Refund Funds Safely
**As a** settlement service,  
**I want** to apply partial or full `'release'` and `'refund'` events to a `'funded'` escrow ledger,  
**so that** funds are transferred accurately while conserving `principalCents` and automatically closing the escrow once `heldCents` reaches `0n`.

### US-3: Freeze and Unfreeze Disputed Escrows
**As a** dispute resolution specialist,  
**I want** to `'freeze'` a `'funded'` escrow and later `'unfreeze'` it back to `'funded'` with zero monetary movement,  
**so that** releases and refunds are blocked during an investigation and can resume once resolved.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,  
**I want** duplicate events sharing an already-applied `eventId` to return the ledger unchanged regardless of its current state,  
**so that** at-least-once message delivery never double-spends funds or raises spurious state errors.

---

## 5. EARS Functional Requirements

### 5.1 Opening an Escrow (`openEscrow`)

- **REQ-01**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
- **REQ-02**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.

### 5.2 Idempotent Duplicate Event Handling (`applyEscrowEvent`)

- **REQ-03**: WHEN `applyEscrowEvent(ledger, event)` is called and `ledger.appliedEventIds` already contains `event.eventId`, THE SYSTEM SHALL return `ledger` unchanged without throwing, regardless of whether `ledger.state` is `'funded'`, `'frozen'`, or `'closed'`.

### 5.3 Freeze and Unfreeze Transitions (`applyEscrowEvent`)

- **REQ-04**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId` and `event.action === 'freeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-05**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId` and `event.action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-06**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId`, `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with identical cent balances, `state: 'frozen'`, and `event.eventId` appended to `appliedEventIds`.
- **REQ-07**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId`, `event.action === 'freeze'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-08**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId`, `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with identical cent balances, `state: 'funded'`, and `event.eventId` appended to `appliedEventIds`.
- **REQ-09**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId`, `event.action === 'unfreeze'`, and `ledger.state !== 'frozen'` (`'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

### 5.4 Release and Refund Transitions (`applyEscrowEvent`)

- **REQ-10**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId` and `event.action` in `('release', 'refund')` while `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-11**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId` and `event.action` in `('release', 'refund')` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-12**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId`, `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `releasedCents: ledger.releasedCents + event.amountCents`, unchanged `principalCents` and `refundedCents`, `state: (ledger.heldCents - event.amountCents === 0n) ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.
- **REQ-13**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `event.eventId`, `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `refundedCents: ledger.refundedCents + event.amountCents`, unchanged `principalCents` and `releasedCents`, `state: (ledger.heldCents - event.amountCents === 0n) ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.

### 5.5 Conservation & Immutability

- **REQ-14**: WHEN any valid event is applied via `applyEscrowEvent(ledger, event)`, THE SYSTEM SHALL preserve `next.heldCents + next.releasedCents + next.refundedCents === next.principalCents` and leave the prior `ledger` object and its `appliedEventIds` array unmodified.

---

## 6. Acceptance Scenarios

#### Scenario: Open a valid funded escrow ledger
- **GIVEN** a positive principal amount of `10000n` cents
- **WHEN** `openEscrow(10000n)` is called
- **THEN** the returned `EscrowLedger` has `principalCents: 10000n`, `heldCents: 10000n`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`

#### Scenario: Reject non-positive principal on openEscrow
- **GIVEN** a principal amount of `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** the system throws a descriptive `Error`

#### Scenario: Partial release keeps escrow funded and conserves principal
- **GIVEN** a `'funded'` ledger with `principalCents: 10000n`, `heldCents: 10000n`, `releasedCents: 0n`, `refundedCents: 0n`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'rel-1', action: 'release', amountCents: 4000n }`
- **THEN** the returned ledger has `heldCents: 6000n`, `releasedCents: 4000n`, `refundedCents: 0n`, `state: 'funded'`, `appliedEventIds: ['rel-1']`, and `heldCents + releasedCents + refundedCents === principalCents`

#### Scenario: Combined partial release and remaining refund closes escrow
- **GIVEN** a `'funded'` ledger with `principalCents: 10000n`, `heldCents: 6000n`, `releasedCents: 4000n`, `refundedCents: 0n`, `appliedEventIds: ['rel-1']`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'ref-1', action: 'refund', amountCents: 6000n }`
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 4000n`, `refundedCents: 6000n`, `state: 'closed'`, `appliedEventIds: ['rel-1', 'ref-1']`, and `heldCents + releasedCents + refundedCents === 10000n`

#### Scenario: Reject release or refund with out-of-range amount
- **GIVEN** a `'funded'` ledger with `heldCents: 5000n`
- **WHEN** `applyEscrowEvent` is called with `action: 'release'` or `action: 'refund'` and `amountCents` equal to `0n`, `-10n`, or `5001n`
- **THEN** the system throws a descriptive `Error`

#### Scenario: Freeze blocks monetary actions until unfrozen
- **GIVEN** a `'funded'` ledger with `heldCents: 5000n`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'frz-1', action: 'freeze', amountCents: 0n }`
- **THEN** the returned ledger has `state: 'frozen'`, `heldCents: 5000n`, and `appliedEventIds: ['frz-1']`
- **AND WHEN** a new `'release'` or `'refund'` event is applied to the frozen ledger
- **THEN** the system throws a descriptive `Error`
- **AND WHEN** `{ eventId: 'unfrz-1', action: 'unfreeze', amountCents: 0n }` is applied to the frozen ledger
- **THEN** the returned ledger has `state: 'funded'` and `appliedEventIds: ['frz-1', 'unfrz-1']`, allowing subsequent releases and refunds

#### Scenario: Reject freeze or unfreeze with non-zero amountCents
- **GIVEN** a `'funded'` ledger (for `'freeze'`) or a `'frozen'` ledger (for `'unfreeze'`)
- **WHEN** `applyEscrowEvent` is called with `amountCents: 1n` or `amountCents: -1n`
- **THEN** the system throws a descriptive `Error`

#### Scenario: Reject invalid state transitions for freeze, unfreeze, release, and refund
- **GIVEN** a ledger in `'frozen'` state when applying a new `'freeze'`, a ledger in `'funded'` state when applying a new `'unfreeze'`, or a ledger in `'closed'` state when applying any new `'release'`, `'refund'`, `'freeze'`, or `'unfreeze'`
- **WHEN** `applyEscrowEvent` is called with a fresh `eventId`
- **THEN** the system throws a descriptive `Error`

#### Scenario: Duplicate eventId is idempotent in funded, frozen, and closed states
- **GIVEN** a ledger whose `appliedEventIds` already contains `'evt-1'` in `'funded'`, `'frozen'`, or `'closed'` state
- **WHEN** `applyEscrowEvent` is called again with an event having `eventId: 'evt-1'`
- **THEN** the system returns the ledger unchanged without throwing and without duplicating `'evt-1'` in `appliedEventIds`

#### Scenario: Prior ledger snapshot remains immutable after event application
- **GIVEN** a `'funded'` ledger `ledger0`
- **WHEN** `const ledger1 = applyEscrowEvent(ledger0, { eventId: 'rel-1', action: 'release', amountCents: 100n })`
- **THEN** `ledger0.heldCents`, `ledger0.releasedCents`, `ledger0.state`, and `ledger0.appliedEventIds` remain unchanged and distinct from `ledger1`
