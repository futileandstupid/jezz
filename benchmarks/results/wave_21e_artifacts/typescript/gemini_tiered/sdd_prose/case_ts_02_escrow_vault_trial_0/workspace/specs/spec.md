# Specification: Immutable Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines an immutable, exact-integer (`bigint`) escrow ledger state machine implemented in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts` with `node:test` verification at `tests/escrow.test.ts`. The module manages escrow lifecycle transitions (`funded`, `frozen`, `closed`), enforces idempotent event application by `eventId`, validates state and amount preconditions, and strictly conserves `principalCents` across all operations.

## 2. Public API Contract

### Module Paths
- Implementation: `src/escrow.ts`
- Tests: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types & Interfaces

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
```

### Exported Functions

```ts
export function openEscrow(principalCents: bigint): EscrowLedger;

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent
): EscrowLedger;
```

### Type Safety & Runtime Constraints
- Target Node-native TypeScript compatible with `erasableSyntaxOnly` (no `enum`, `namespace`, or parameter properties).
- All function parameters, return types, and interface fields must be explicitly typed without `any`.
- All monetary values must use exact `bigint` integer arithmetic (no floating-point `number` conversions).

## 3. User Stories

### US-1: Open a Funded Escrow
**As a** marketplace platform operator,  
**I want** to open a new escrow ledger with a positive `bigint` principal in cents,  
**so that** buyer funds are tracked accurately from inception with zero floating-point rounding error.

### US-2: Release and Refund Held Funds
**As a** settlement processor,  
**I want** to apply partial or full `release` and `refund` events to a `funded` escrow,  
**so that** funds are disbursed to the seller or returned to the buyer while automatically closing the escrow once `heldCents` reaches `0n`.

### US-3: Freeze and Unfreeze Disputed Escrows
**As a** dispute resolution specialist,  
**I want** to `freeze` a `funded` escrow to block disbursements and `unfreeze` it once resolved,  
**so that** funds cannot move while a dispute is under review.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,  
**I want** duplicate `eventId` deliveries to return the ledger unchanged in any state (`funded`, `frozen`, or `closed`),  
**so that** at-least-once message delivery never double-spends funds or fails idempotent retries.

### US-5: Strict Conservation & Validation
**As a** financial auditor,  
**I want** invalid amounts, illegal state transitions, and non-positive principals to throw descriptive errors without mutating the existing ledger,  
**so that** `heldCents + releasedCents + refundedCents === principalCents` holds unconditionally.

## 4. EARS Requirements

### Opening an Escrow
- **REQ-001**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
- **REQ-002**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.

### Idempotency
- **REQ-003**: WHEN `applyEscrowEvent(ledger, event)` is called with an `event.eventId` already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`).

### Release and Refund Actions
- **REQ-004**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` equal to `'release'` or `'refund'` while `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-005**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` equal to `'release'` or `'refund'` while `ledger.state` is `'funded'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-006**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `releasedCents: ledger.releasedCents + event.amountCents`, `refundedCents: ledger.refundedCents`, `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`, and `state: 'closed'` if the new `heldCents === 0n` or `'funded'` otherwise.
- **REQ-007**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `refundedCents: ledger.refundedCents + event.amountCents`, `releasedCents: ledger.releasedCents`, `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`, and `state: 'closed'` if the new `heldCents === 0n` or `'funded'` otherwise.

### Freeze and Unfreeze Actions
- **REQ-008**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` equal to `'freeze'` or `'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-009**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, unchanged balances, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.
- **REQ-010**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` while `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-011**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, unchanged balances, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.
- **REQ-012**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` while `ledger.state` is `'funded'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.

### Invariants & Immutability
- **REQ-013**: WHILE any valid sequence of operations is executed on an `EscrowLedger`, THE SYSTEM SHALL preserve `heldCents + releasedCents + refundedCents === principalCents`, `heldCents >= 0n`, `releasedCents >= 0n`, `refundedCents >= 0n`, and `state === 'closed'` if and only if `heldCents === 0n`.
- **REQ-014**: WHEN `applyEscrowEvent(ledger, event)` succeeds, THE SYSTEM SHALL NOT mutate the input `ledger` or its `appliedEventIds` array.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with positive principal
- **GIVEN** a positive principal amount `10000n`
- **WHEN** `openEscrow(10000n)` is called
- **THEN** it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`

#### Scenario: Reject non-positive principal
- **GIVEN** a principal amount of `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws an `Error` describing that `principalCents` must be greater than `0n`

#### Scenario: Partial release and partial refund leading to automatic closure
- **GIVEN** a funded escrow opened with `1000n`
- **WHEN** a `'release'` event (`evt-1`, `400n`) is applied, followed by a `'refund'` event (`evt-2`, `600n`)
- **THEN** after `evt-1`, `heldCents` is `600n`, `releasedCents` is `400n`, `refundedCents` is `0n`, `state` is `'funded'`, and `appliedEventIds` is `['evt-1']`
- **AND** after `evt-2`, `heldCents` is `0n`, `releasedCents` is `400n`, `refundedCents` is `600n`, `state` is `'closed'`, `appliedEventIds` is `['evt-1', 'evt-2']`, and `heldCents + releasedCents + refundedCents === 1000n`

#### Scenario: Reject release or refund with out-of-range amount
- **GIVEN** a funded escrow with `heldCents === 500n`
- **WHEN** a `'release'` or `'refund'` event is applied with `amountCents` of `0n`, `-1n`, or `501n`
- **THEN** `applyEscrowEvent` throws a descriptive `Error`

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a funded escrow with `heldCents === 1000n`
- **WHEN** a `'freeze'` event (`evt-f1`, `0n`) is applied
- **THEN** `state` becomes `'frozen'`, balances remain unchanged, and `appliedEventIds` contains `'evt-f1'`
- **AND WHEN** an `'unfreeze'` event (`evt-u1`, `0n`) is applied
- **THEN** `state` returns to `'funded'`, balances remain unchanged, and `appliedEventIds` contains `['evt-f1', 'evt-u1']`

#### Scenario: Reject freeze or unfreeze with non-zero amount
- **GIVEN** a funded or frozen escrow
- **WHEN** a `'freeze'` or `'unfreeze'` event is applied with `amountCents === 1n` or `-1n`
- **THEN** `applyEscrowEvent` throws a descriptive `Error`

#### Scenario: Reject release or refund while frozen or closed
- **GIVEN** an escrow in `'frozen'` state or `'closed'` state
- **WHEN** a new `'release'` or `'refund'` event is applied
- **THEN** `applyEscrowEvent` throws a descriptive `Error`

#### Scenario: Reject invalid freeze/unfreeze state transitions
- **GIVEN** an escrow in `'frozen'` state, a `'freeze'` event with a new `eventId` is applied; OR in `'funded'` state, an `'unfreeze'` event with a new `eventId` is applied; OR in `'closed'` state, a `'freeze'` or `'unfreeze'` event with a new `eventId` is applied
- **WHEN** `applyEscrowEvent` is called
- **THEN** it throws a descriptive `Error`

#### Scenario: Duplicate eventId is idempotent in funded, frozen, and closed states
- **GIVEN** an escrow where `'evt-1'` has already been applied
- **WHEN** `applyEscrowEvent` is called again with `eventId: 'evt-1'` while the ledger is in `'funded'`, `'frozen'`, or `'closed'` state
- **THEN** `applyEscrowEvent` returns the exact `ledger` unchanged without throwing or duplicating `'evt-1'` in `appliedEventIds`

#### Scenario: Immutability of prior ledger snapshots
- **GIVEN** a funded escrow snapshot `ledger0`
- **WHEN** `applyEscrowEvent(ledger0, event)` produces `ledger1`
- **THEN** `ledger0` and `ledger0.appliedEventIds` remain completely unmodified
