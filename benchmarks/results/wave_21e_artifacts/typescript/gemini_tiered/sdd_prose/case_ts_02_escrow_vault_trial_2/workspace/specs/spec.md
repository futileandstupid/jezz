# Specification: Escrow Ledger State Machine (`src/escrow.ts`)

## 1. Overview

This specification defines an immutable, exact-integer (`bigint`) escrow ledger module in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts`, accompanied by a `node:test` verification suite at `tests/escrow.test.ts`. The module manages opening an escrow account with a positive cent principal and applying idempotent escrow lifecycle events (`release`, `refund`, `freeze`, `unfreeze`) while strictly conserving `principalCents` across all transitions.

---

## 2. Public Module & API Signatures

Target files:
- Implementation: `src/escrow.ts`
- Unit tests: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)

Exact exported TypeScript signatures in `src/escrow.ts` (strictly compatible with `erasableSyntaxOnly`, no `any`, explicit parameter/return annotations, and `readonly` data structures):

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

## 3. Persona User Stories

### US-1: Open a Funded Escrow Ledger
**As a** marketplace payment orchestrator,  
**I want** to open a new escrow ledger with an exact positive `bigint` principal in cents,  
**so that** buyer funds are tracked in a `'funded'` state with zero floating-point rounding drift.

### US-2: Release and Refund Funds with Strict Conservation
**As a** settlement service,  
**I want** to apply partial or full `'release'` and `'refund'` events against a `'funded'` escrow ledger,  
**so that** payouts and refunds decrement `heldCents`, increment `releasedCents` or `refundedCents`, automatically close the escrow when `heldCents` reaches `0n`, and strictly conserve `principalCents`.

### US-3: Freeze and Unfreeze Disputed Escrows
**As a** dispute-resolution operator,  
**I want** to `'freeze'` a `'funded'` escrow to halt disbursements and `'unfreeze'` it back to `'funded'` once resolved,  
**so that** no funds can be released or refunded while a dispute is active.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,  
**I want** duplicate `eventId` deliveries to return the ledger unchanged in any state (`'funded'`, `'frozen'`, or `'closed'`),  
**so that** at-least-once message delivery never double-spends funds or fails on replayed events.

### US-5: Safe Failure on Invalid Inputs and State Violations
**As a** platform reliability engineer,  
**I want** invalid principals, zero/negative or over-limit amounts, non-zero amounts on freeze/unfreeze, and disallowed state transitions to throw descriptive `Error` exceptions without mutating the existing ledger,  
**so that** accounting invariants are never silently violated.

---

## 4. EARS Requirements

### 4.1 Opening an Escrow (`openEscrow`)
- **REQ-OPEN-01:** WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents` equal to the input, `heldCents` equal to `principalCents`, `releasedCents` equal to `0n`, `refundedCents` equal to `0n`, `state` equal to `'funded'`, and `appliedEventIds` equal to an empty readonly array `[]`.
- **REQ-OPEN-02:** WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.

### 4.2 Idempotency & Input Validation (`applyEscrowEvent`)
- **REQ-IDEM-01:** WHEN `applyEscrowEvent(ledger, event)` is called and `event.eventId` is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`).
- **REQ-VAL-01:** WHEN `applyEscrowEvent(ledger, event)` is called with an empty or whitespace-only `event.eventId` not already applied, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-VAL-02:** WHEN `applyEscrowEvent(ledger, event)` is called with an unrecognized `event.action` at runtime, THE SYSTEM SHALL throw a descriptive `Error`.

### 4.3 Freeze and Unfreeze Transitions
- **REQ-FRZ-01:** WHEN `event.action` is `'freeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-FRZ-02:** WHEN `event.action` is `'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state` set to `'frozen'`, all cent balances unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-FRZ-03:** WHEN `event.action` is `'freeze'` and `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-UNFRZ-01:** WHEN `event.action` is `'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-UNFRZ-02:** WHEN `event.action` is `'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state` set to `'funded'`, all cent balances unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-UNFRZ-03:** WHEN `event.action` is `'unfreeze'` and `ledger.state` is `'funded'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release and Refund Transitions
- **REQ-REL-01:** WHEN `event.action` is `'release'` and `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-REL-02:** WHEN `event.action` is `'release'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-REL-03:** WHEN `event.action` is `'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents = ledger.heldCents - event.amountCents`, `releasedCents = ledger.releasedCents + event.amountCents`, `refundedCents = ledger.refundedCents`, `state = nextHeldCents === 0n ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.
- **REQ-REF-01:** WHEN `event.action` is `'refund'` and `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-REF-02:** WHEN `event.action` is `'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-REF-03:** WHEN `event.action` is `'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents = ledger.heldCents - event.amountCents`, `refundedCents = ledger.refundedCents + event.amountCents`, `releasedCents = ledger.releasedCents`, `state = nextHeldCents === 0n ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.

### 4.5 Invariants, Immutability, & Engineering Constraints
- **REQ-INV-01:** THE SYSTEM SHALL strictly conserve principal cents on every valid ledger returned by `openEscrow` and `applyEscrowEvent` such that `heldCents + releasedCents + refundedCents === principalCents` using exact `bigint` arithmetic only.
- **REQ-INV-02:** THE SYSTEM SHALL ensure `state === 'closed'` if and only if `heldCents === 0n` after any `release` or `refund` transition.
- **REQ-INV-03:** THE SYSTEM SHALL never mutate the input `ledger` object or its `appliedEventIds` array when executing `applyEscrowEvent`.
- **REQ-INV-04:** THE SYSTEM SHALL use Node-native TypeScript (`erasableSyntaxOnly`) with explicit type annotations, no `any`, and a clean action-dispatch lookup table rather than a long `if/else if` chain.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with a valid positive principal
- **GIVEN** a positive principal amount `10_000n`
- **WHEN** `openEscrow(10_000n)` is called
- **THEN** it returns `{ principalCents: 10_000n, heldCents: 10_000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`
- **AND** `heldCents + releasedCents + refundedCents === principalCents` holds.

#### Scenario: Reject opening escrow with zero or negative principal
- **GIVEN** `principalCents` equal to `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws a descriptive `Error`.

#### Scenario: Partial release keeps escrow funded and conserves principal
- **GIVEN** a `'funded'` ledger with `principalCents: 10_000n`, `heldCents: 10_000n`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-1', action: 'release', amountCents: 4_000n })` is called
- **THEN** the returned ledger has `heldCents: 6_000n`, `releasedCents: 4_000n`, `refundedCents: 0n`, `state: 'funded'`, `appliedEventIds: ['evt-1']`
- **AND** the original `ledger` and its `appliedEventIds` remain unmutated.

#### Scenario: Final refund after partial release closes escrow and conserves principal
- **GIVEN** a `'funded'` ledger with `principalCents: 10_000n`, `heldCents: 6_000n`, `releasedCents: 4_000n`, `refundedCents: 0n`, `appliedEventIds: ['evt-1']`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-2', action: 'refund', amountCents: 6_000n })` is called
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 4_000n`, `refundedCents: 6_000n`, `state: 'closed'`, `appliedEventIds: ['evt-1', 'evt-2']`
- **AND** `0n + 4_000n + 6_000n === 10_000n`.

#### Scenario: Full single release closes escrow immediately
- **GIVEN** a `'funded'` ledger with `principalCents: 2_500n`, `heldCents: 2_500n`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-full', action: 'release', amountCents: 2_500n })` is called
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 2_500n`, `refundedCents: 0n`, `state: 'closed'`, `appliedEventIds: ['evt-full']`.

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a `'funded'` ledger with `principalCents: 5_000n`, `heldCents: 5_000n`
- **WHEN** `{ eventId: 'evt-freeze', action: 'freeze', amountCents: 0n }` is applied
- **THEN** the ledger transitions to `state: 'frozen'` with unchanged balances and `appliedEventIds: ['evt-freeze']`
- **AND WHEN** `{ eventId: 'evt-unfreeze', action: 'unfreeze', amountCents: 0n }` is subsequently applied
- **THEN** the ledger transitions back to `state: 'funded'` with unchanged balances and `appliedEventIds: ['evt-freeze', 'evt-unfreeze']`.

#### Scenario: Reject non-zero amount on freeze or unfreeze
- **GIVEN** a `'funded'` ledger (for `'freeze'`) or `'frozen'` ledger (for `'unfreeze'`)
- **WHEN** `applyEscrowEvent` is called with `amountCents: 1n` or `amountCents: -1n`
- **THEN** it throws a descriptive `Error`.

#### Scenario: Reject release or refund while frozen or closed
- **GIVEN** a ledger in `'frozen'` or `'closed'` state
- **WHEN** `applyEscrowEvent` is called with a new `eventId` and `action` `'release'` or `'refund'`
- **THEN** it throws a descriptive `Error`.

#### Scenario: Reject release or refund with out-of-range amount
- **GIVEN** a `'funded'` ledger with `heldCents: 1_000n`
- **WHEN** `applyEscrowEvent` is called with `action` `'release'` or `'refund'` and `amountCents` of `0n`, `-10n`, or `1_001n`
- **THEN** it throws a descriptive `Error`.

#### Scenario: Reject invalid freeze/unfreeze state transitions
- **GIVEN** a `'frozen'` ledger when applying a new `'freeze'`, a `'funded'` ledger when applying a new `'unfreeze'`, or a `'closed'` ledger when applying a new `'freeze'` or `'unfreeze'`
- **WHEN** `applyEscrowEvent` is called with `amountCents: 0n`
- **THEN** it throws a descriptive `Error`.

#### Scenario: Duplicate eventId is idempotent in funded, frozen, and closed states
- **GIVEN** a ledger whose `appliedEventIds` already contains `'evt-1'` while the ledger is in `'funded'`, `'frozen'`, or `'closed'` state
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-1', action: 'release', amountCents: 4_000n })` is called again
- **THEN** it returns `ledger` unchanged without throwing and without duplicating `'evt-1'` in `appliedEventIds`.
