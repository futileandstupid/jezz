# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines an immutable, exact-integer (`bigint`) escrow ledger module implemented in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts`, accompanied by a `node:test` verification suite at `tests/escrow.test.ts`.

The escrow ledger manages a fixed principal amount in integer cents (`bigint`) across three lifecycle states (`'funded'`, `'frozen'`, `'closed'`), supporting idempotent event application (`'release'`, `'refund'`, `'freeze'`, `'unfreeze'`) while strictly conserving principal funds (`heldCents + releasedCents + refundedCents === principalCents`).

---

## 2. Public Module, Type, and Function Signatures

### Module Paths
- Implementation: `src/escrow.ts`
- Unit tests: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types and Interfaces (`src/escrow.ts`)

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

### Type Safety & Runtime Constraints
- Target Node-native TypeScript compatible with `erasableSyntaxOnly` (no TypeScript `enum`, no parameter properties, no `namespace`).
- All function parameters, return types, and `readonly` interface fields must be explicitly typed without `any`.
- All monetary values use `bigint` integer cents; floating-point (`number`) arithmetic is forbidden.

---

## 3. Persona User Stories

### Story 1 — Open a Funded Escrow Account
As a **marketplace payment orchestrator**, I want to open a new escrow ledger with a strictly positive `bigint` principal amount in cents, so that buyer funds are tracked accurately from initialization with zero released or refunded balances.

### Story 2 — Release and Refund Funds with Strict Conservation
As a **settlement service**, I want to apply partial or full `'release'` and `'refund'` events against a `'funded'` escrow ledger, so that funds are disbursed accurately, the principal conservation invariant (`heldCents + releasedCents + refundedCents === principalCents`) always holds, and the escrow transitions to `'closed'` automatically when `heldCents` reaches `0n`.

### Story 3 — Freeze and Unfreeze Disputed Escrows
As a **dispute resolution operator**, I want to `'freeze'` a `'funded'` escrow and later `'unfreeze'` a `'frozen'` escrow with `amountCents === 0n`, so that no releases or refunds can occur while a dispute is under review.

### Story 4 — Idempotent Event Replay Across Any State
As a **distributed event consumer**, I want replaying an `EscrowEvent` with an `eventId` already present in `ledger.appliedEventIds` to return the existing `ledger` unchanged regardless of whether the escrow is `'funded'`, `'frozen'`, or `'closed'`, so that at-least-once message delivery never double-spends or fails on duplicate deliveries.

### Story 5 — Reject Invalid Transitions and Out-of-Bounds Amounts
As a **financial integrity auditor**, I want invalid principal amounts, invalid state transitions, non-zero amounts on freeze/unfreeze actions, and out-of-range release/refund amounts to throw descriptive `Error` exceptions without mutating the ledger, so that corrupt state can never be committed.

---

## 4. EARS Requirements

### 4.1 Escrow Initialization (`openEscrow`)
- **REQ-01**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
- **REQ-02**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n` (zero or negative), THE SYSTEM SHALL throw a descriptive `Error`.

### 4.2 Idempotency (`applyEscrowEvent`)
- **REQ-03**: WHEN `applyEscrowEvent(ledger, event)` is called and `ledger.appliedEventIds` already contains `event.eventId`, THE SYSTEM SHALL return `ledger` unchanged in any state (`'funded'`, `'frozen'`, or `'closed'`), without throwing and without appending `event.eventId` again.

### 4.3 Freeze and Unfreeze Actions (`applyEscrowEvent`)
- **REQ-04**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId` and `event.action` equal to `'freeze'` or `'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-05**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, unchanged cent balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-06**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'freeze'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-07**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, unchanged cent balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-08**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'unfreeze'`, and `ledger.state !== 'frozen'` (`'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release and Refund Actions (`applyEscrowEvent`)
- **REQ-09**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action` equal to `'release'` or `'refund'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-10**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action` equal to `'release'` or `'refund'`, and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-11**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents = ledger.heldCents - event.amountCents`, `releasedCents = ledger.releasedCents + event.amountCents`, `refundedCents = ledger.refundedCents`, `appliedEventIds` has `event.eventId` appended, and `state` is `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`).
- **REQ-12**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents = ledger.heldCents - event.amountCents`, `refundedCents = ledger.refundedCents + event.amountCents`, `releasedCents = ledger.releasedCents`, `appliedEventIds` has `event.eventId` appended, and `state` is `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`).

### 4.5 Conservation & Immutability Invariants
- **REQ-13**: THE SYSTEM SHALL conserve principal cents across every valid operation such that `ledger.heldCents + ledger.releasedCents + ledger.refundedCents === ledger.principalCents` and `ledger.heldCents >= 0n`, `ledger.releasedCents >= 0n`, `ledger.refundedCents >= 0n`.
- **REQ-14**: THE SYSTEM SHALL treat `EscrowLedger` and `appliedEventIds` as immutable; `applyEscrowEvent` SHALL NOT mutate the input `ledger` or its `appliedEventIds` array.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
GIVEN a positive principal amount of `10_000n` cents
WHEN `openEscrow(10_000n)` is called
THEN it returns an `EscrowLedger` with `principalCents: 10_000n`, `heldCents: 10_000n`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.

#### Scenario: Reject non-positive principal on open
GIVEN a principal amount of `0n` or `-500n`
WHEN `openEscrow(principalCents)` is called
THEN it throws a descriptive `Error`.

#### Scenario: Partial release keeps escrow funded and conserves principal
GIVEN a `'funded'` ledger opened with `10_000n` cents
WHEN `applyEscrowEvent` is called with `{ eventId: 'evt-1', action: 'release', amountCents: 4_000n }`
THEN it returns a new ledger with `heldCents: 6_000n`, `releasedCents: 4_000n`, `refundedCents: 0n`, `state: 'funded'`, `appliedEventIds: ['evt-1']`
AND `heldCents + releasedCents + refundedCents === 10_000n`
AND the original ledger remains unchanged.

#### Scenario: Partial refund followed by remaining release closes escrow
GIVEN a `'funded'` ledger with `principalCents: 10_000n`, `heldCents: 6_000n`, `releasedCents: 4_000n`, `refundedCents: 0n`, `appliedEventIds: ['evt-1']`
WHEN `applyEscrowEvent` is called with `{ eventId: 'evt-2', action: 'refund', amountCents: 2_500n }`
AND then `applyEscrowEvent` is called with `{ eventId: 'evt-3', action: 'release', amountCents: 3_500n }`
THEN the final ledger has `heldCents: 0n`, `releasedCents: 7_500n`, `refundedCents: 2_500n`, `state: 'closed'`, and `appliedEventIds: ['evt-1', 'evt-2', 'evt-3']`
AND `heldCents + releasedCents + refundedCents === 10_000n`.

#### Scenario: Full refund closes escrow immediately
GIVEN a `'funded'` ledger opened with `5_000n` cents
WHEN `applyEscrowEvent` is called with `{ eventId: 'evt-refund-all', action: 'refund', amountCents: 5_000n }`
THEN it returns a ledger with `heldCents: 0n`, `releasedCents: 0n`, `refundedCents: 5_000n`, `state: 'closed'`, and `appliedEventIds: ['evt-refund-all']`.

#### Scenario: Freeze and unfreeze cycle with zero amount
GIVEN a `'funded'` ledger opened with `10_000n` cents
WHEN `applyEscrowEvent` is called with `{ eventId: 'evt-freeze', action: 'freeze', amountCents: 0n }`
THEN the ledger transitions to `state: 'frozen'` with `heldCents: 10_000n` and `appliedEventIds: ['evt-freeze']`
WHEN `applyEscrowEvent` is then called with `{ eventId: 'evt-unfreeze', action: 'unfreeze', amountCents: 0n }`
THEN the ledger transitions back to `state: 'funded'` with `heldCents: 10_000n` and `appliedEventIds: ['evt-freeze', 'evt-unfreeze']`.

#### Scenario: Freeze or unfreeze with non-zero amount throws
GIVEN a `'funded'` ledger (for `'freeze'`) or `'frozen'` ledger (for `'unfreeze'`)
WHEN `applyEscrowEvent` is called with `amountCents: 1n` or `amountCents: -1n`
THEN it throws a descriptive `Error`.

#### Scenario: Release or refund while frozen throws
GIVEN a `'frozen'` ledger with `heldCents: 10_000n`
WHEN `applyEscrowEvent` is called with a new `eventId` and `action: 'release'` or `action: 'refund'` and `amountCents: 1_000n`
THEN it throws a descriptive `Error`.

#### Scenario: Any new event on a closed escrow throws
GIVEN a `'closed'` ledger with `heldCents: 0n`
WHEN `applyEscrowEvent` is called with a new `eventId` and any `action` (`'release'`, `'refund'`, `'freeze'`, `'unfreeze'`)
THEN it throws a descriptive `Error`.

#### Scenario: Release or refund with out-of-range amount throws
GIVEN a `'funded'` ledger with `heldCents: 5_000n`
WHEN `applyEscrowEvent` is called with a new `eventId`, `action: 'release'` or `'refund'`, and `amountCents` of `0n`, `-100n`, or `5_001n`
THEN it throws a descriptive `Error`.

#### Scenario: Invalid freeze/unfreeze state transitions throw
GIVEN a `'frozen'` ledger
WHEN `applyEscrowEvent` is called with a new `eventId`, `action: 'freeze'`, `amountCents: 0n`
THEN it throws a descriptive `Error`
GIVEN a `'funded'` ledger
WHEN `applyEscrowEvent` is called with a new `eventId`, `action: 'unfreeze'`, `amountCents: 0n`
THEN it throws a descriptive `Error`.

#### Scenario: Duplicate eventId returns ledger unchanged in funded, frozen, and closed states
GIVEN a ledger in `'funded'`, `'frozen'`, or `'closed'` state whose `appliedEventIds` contains `'evt-dup'`
WHEN `applyEscrowEvent` is called again with `eventId: 'evt-dup'` (even in `'frozen'` or `'closed'` state)
THEN it returns the exact `ledger` unchanged without throwing and without modifying `appliedEventIds` or balances.
