# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines an immutable, exact-integer (`bigint`) escrow ledger module in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts` with a `node:test` verification suite at `tests/escrow.test.ts`. The ledger tracks escrowed funds in whole cents, enforces state transitions (`funded`, `frozen`, `closed`), guarantees idempotent event application by `eventId`, and strictly conserves `principalCents` across all operations.

## 2. Public API & Exact Signatures

Module path: `src/escrow.ts`
Test suite path: `tests/escrow.test.ts`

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

## 3. Persona User Stories

### US-1: Open an Escrow Ledger
As a **marketplace payment operator**, I want to open a new escrow ledger with a positive `bigint` principal in cents, so that funds are safely held in the `funded` state with zero released and zero refunded amounts.

### US-2: Release or Refund Escrowed Funds
As an **escrow settlement service**, I want to apply partial or full `release` and `refund` events to a `funded` escrow ledger, so that funds are disbursed accurately without floating-point drift and the ledger automatically closes once `heldCents` reaches `0n`.

### US-3: Freeze and Unfreeze Disputed Escrows
As a **dispute resolution officer**, I want to `freeze` a `funded` escrow and later `unfreeze` it back to `funded`, so that no releases or refunds can occur while a dispute is under investigation.

### US-4: Idempotent Event Replay
As a **distributed message consumer**, I want duplicate `eventId` deliveries to return the existing ledger unchanged regardless of its current state, so that at-least-once event retries never double-disburse funds or fail spuriously.

## 4. EARS Requirements

### 4.1 Escrow Initialization (`openEscrow`)
- **REQ-001**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents` equal to the input, `heldCents === principalCents`, `releasedCents === 0n`, `refundedCents === 0n`, `state === 'funded'`, and `appliedEventIds` equal to an empty readonly array `[]`.
- **REQ-002**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error` (e.g., `RangeError`).

### 4.2 Idempotency (`applyEscrowEvent`)
- **REQ-003**: WHEN `applyEscrowEvent(ledger, event)` is called and `ledger.appliedEventIds` already contains `event.eventId`, THE SYSTEM SHALL return `ledger` unchanged without mutating state or throwing, regardless of whether `ledger.state` is `'funded'`, `'frozen'`, or `'closed'`.
- **REQ-004**: WHEN `applyEscrowEvent(ledger, event)` is called with an empty or whitespace-only `event.eventId`, THE SYSTEM SHALL throw a descriptive `Error`.

### 4.3 Freeze and Unfreeze Transitions
- **REQ-005**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-006**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-007**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state === 'frozen'`, unchanged monetary balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-008**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-009**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state === 'funded'`, unchanged monetary balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-010**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and `ledger.state` is `'funded'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release and Refund Transitions
- **REQ-011**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` or `event.action === 'refund'` and `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-012**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` or `event.action === 'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-013**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents = ledger.heldCents - event.amountCents`, `releasedCents = ledger.releasedCents + event.amountCents`, `refundedCents = ledger.refundedCents`, `state = (nextHeldCents === 0n ? 'closed' : 'funded')`, and `event.eventId` appended to `appliedEventIds`.
- **REQ-014**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents = ledger.heldCents - event.amountCents`, `refundedCents = ledger.refundedCents + event.amountCents`, `releasedCents = ledger.releasedCents`, `state = (nextHeldCents === 0n ? 'closed' : 'funded')`, and `event.eventId` appended to `appliedEventIds`.

### 4.5 Invariants, Immutability, & Type Safety
- **REQ-015**: WHEN any valid event is applied to an `EscrowLedger`, THE SYSTEM SHALL preserve the conservation invariant `heldCents + releasedCents + refundedCents === principalCents` using exact `bigint` arithmetic.
- **REQ-016**: WHEN `applyEscrowEvent(ledger, event)` succeeds, THE SYSTEM SHALL not mutate the input `ledger` object or its `appliedEventIds` array.
- **REQ-017**: WHEN `src/escrow.ts` and `tests/escrow.test.ts` are compiled or executed with Node-native TypeScript (`erasableSyntaxOnly`), THE SYSTEM SHALL use explicit type annotations with `readonly` interfaces and zero `any` types.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid principal
- **GIVEN** a positive principal amount of `10000n` cents
- **WHEN** `openEscrow(10000n)` is invoked
- **THEN** the returned `EscrowLedger` has `principalCents === 10000n`, `heldCents === 10000n`, `releasedCents === 0n`, `refundedCents === 0n`, `state === 'funded'`, and `appliedEventIds` equal to `[]`

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is invoked
- **THEN** the system throws a descriptive error

#### Scenario: Partial release keeps escrow funded and conserves principal
- **GIVEN** a `funded` escrow ledger with `principalCents === 10000n` and `heldCents === 10000n`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'evt-1', action: 'release', amountCents: 4000n }`
- **THEN** the returned ledger has `heldCents === 6000n`, `releasedCents === 4000n`, `refundedCents === 0n`, `state === 'funded'`, `appliedEventIds` equal to `['evt-1']`, and `heldCents + releasedCents + refundedCents === 10000n`

#### Scenario: Final refund closes escrow when heldCents reaches zero
- **GIVEN** a `funded` escrow ledger with `principalCents === 10000n`, `heldCents === 6000n`, `releasedCents === 4000n`, and `appliedEventIds === ['evt-1']`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'evt-2', action: 'refund', amountCents: 6000n }`
- **THEN** the returned ledger has `heldCents === 0n`, `releasedCents === 4000n`, `refundedCents === 6000n`, `state === 'closed'`, `appliedEventIds` equal to `['evt-1', 'evt-2']`, and `heldCents + releasedCents + refundedCents === 10000n`

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `funded` escrow ledger with `heldCents === 5000n`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'evt-freeze', action: 'freeze', amountCents: 0n }` followed by `{ eventId: 'evt-unfreeze', action: 'unfreeze', amountCents: 0n }`
- **THEN** the first call produces `state === 'frozen'` with `heldCents === 5000n`, and the second call produces `state === 'funded'` with `heldCents === 5000n` and `appliedEventIds` containing both event IDs

#### Scenario: Freeze or unfreeze with non-zero amount is rejected
- **GIVEN** a `funded` or `frozen` escrow ledger
- **WHEN** `applyEscrowEvent` is called with `action: 'freeze'` or `action: 'unfreeze'` and `amountCents: 1n` (or `-1n`)
- **THEN** the system throws a descriptive error

#### Scenario: Release or refund while frozen or closed is rejected
- **GIVEN** an escrow ledger in `'frozen'` or `'closed'` state
- **WHEN** `applyEscrowEvent` is called with a new `eventId` and `action: 'release'` or `action: 'refund'`
- **THEN** the system throws a descriptive error

#### Scenario: Release or refund with out-of-range amount is rejected
- **GIVEN** a `funded` escrow ledger with `heldCents === 1000n`
- **WHEN** `applyEscrowEvent` is called with `action: 'release'` or `action: 'refund'` and `amountCents` equal to `0n`, `-10n`, or `1001n`
- **THEN** the system throws a descriptive error

#### Scenario: Duplicate eventId returns ledger unchanged in any state
- **GIVEN** an escrow ledger in `'funded'`, `'frozen'`, or `'closed'` state whose `appliedEventIds` already includes `'evt-1'`
- **WHEN** `applyEscrowEvent` is called again with `eventId: 'evt-1'` (even if the ledger is now `'frozen'` or `'closed'`)
- **THEN** the exact same `ledger` is returned unchanged without throwing and without duplicating `'evt-1'` in `appliedEventIds`
