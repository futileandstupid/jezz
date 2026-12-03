# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines a deterministic, immutable, exact-integer escrow ledger module implemented in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts`, with unit tests using `node:test` at `tests/escrow.test.ts`. All monetary amounts are represented as `bigint` cents to strictly conserve principal across all state transitions.

## 2. Public Module, Types, and Function Signatures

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
  event: EscrowEvent
): EscrowLedger;
```

## 3. Persona User Stories

- **US-1 (Escrow Depositor / Platform Service)**: As a platform service opening an escrow, I want to initialize an `EscrowLedger` with a positive `bigint` principal in cents, so that the full amount is safely held in the `'funded'` state with zero released or refunded cents.
- **US-2 (Payment Processor / Settlement Worker)**: As a settlement worker processing asynchronous payment webhooks, I want `applyEscrowEvent` to be idempotent on `eventId` across every escrow state, so that duplicate event deliveries never double-release, double-refund, or fail unexpectedly.
- **US-3 (Compliance / Dispute Officer)**: As a compliance officer, I want to `'freeze'` a `'funded'` escrow and later `'unfreeze'` it back to `'funded'` with zero monetary movement (`amountCents === 0n`), so that funds are protected from release or refund during a dispute.
- **US-4 (Escrow Beneficiary / Buyer)**: As a beneficiary or buyer, I want partial or full `'release'` and `'refund'` events to update `heldCents`, `releasedCents`, and `refundedCents` using exact `bigint` arithmetic and close the escrow only when `heldCents` reaches `0n`, so that total cents always equal `principalCents`.

## 4. EARS Requirements

### 4.1 Opening an Escrow (`openEscrow`)

- **REQ-1.1**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-1.2**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return an immutable `EscrowLedger` with `principalCents`, `heldCents === principalCents`, `releasedCents === 0n`, `refundedCents === 0n`, `state === 'funded'`, and `appliedEventIds` as an empty array `[]`.

### 4.2 Idempotency (`applyEscrowEvent`)

- **REQ-2.1**: WHEN `applyEscrowEvent(ledger, event)` is called and `event.eventId` is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`) and without throwing.

### 4.3 Freeze and Unfreeze Transitions (`applyEscrowEvent`)

- **REQ-3.1**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId` and `event.action` is `'freeze'` or `'unfreeze'` while `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.2**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-3.3**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'freeze'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.4**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-3.5**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'unfreeze'`, and `ledger.state !== 'frozen'` (`'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release and Refund Transitions (`applyEscrowEvent`)

- **REQ-4.1**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId` and `event.action` is `'release'` or `'refund'` while `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.2**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId` and `event.action` is `'release'` or `'refund'` while `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.3**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `ledger.state === 'funded'`, `event.action === 'release'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents = ledger.heldCents - event.amountCents`, `releasedCents = ledger.releasedCents + event.amountCents`, `refundedCents = ledger.refundedCents`, `event.eventId` is appended to `appliedEventIds`, and `state` is `'closed'` iff the new `heldCents === 0n` (otherwise `'funded'`).
- **REQ-4.4**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `ledger.state === 'funded'`, `event.action === 'refund'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents = ledger.heldCents - event.amountCents`, `refundedCents = ledger.refundedCents + event.amountCents`, `releasedCents = ledger.releasedCents`, `event.eventId` is appended to `appliedEventIds`, and `state` is `'closed'` iff the new `heldCents === 0n` (otherwise `'funded'`).

### 4.5 Conservation, Immutability & Type Safety

- **REQ-5.1**: THE SYSTEM SHALL preserve the exact cent conservation invariant `heldCents + releasedCents + refundedCents === principalCents` on every returned `EscrowLedger`.
- **REQ-5.2**: THE SYSTEM SHALL treat `ledger` and `ledger.appliedEventIds` as immutable inputs, never mutating them in place.
- **REQ-5.3**: THE SYSTEM SHALL compile under Node-native TypeScript (`erasableSyntaxOnly`) with explicit parameter and return types, `readonly` interface properties, and zero `any` types.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
GIVEN a positive principal amount `10000n`
WHEN `openEscrow(10000n)` is called
THEN it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`.

#### Scenario: Reject non-positive principal on open
GIVEN a principal amount of `0n` or `-500n`
WHEN `openEscrow(principalCents)` is called
THEN it throws an `Error`.

#### Scenario: Partial release keeps escrow funded and conserves principal
GIVEN a `'funded'` ledger with `principalCents: 1000n`, `heldCents: 1000n`, `releasedCents: 0n`, `refundedCents: 0n`
WHEN `applyEscrowEvent(ledger, { eventId: 'evt-1', action: 'release', amountCents: 400n })` is called
THEN it returns a new ledger with `heldCents: 600n`, `releasedCents: 400n`, `refundedCents: 0n`, `state: 'funded'`, `appliedEventIds: ['evt-1']`, and `heldCents + releasedCents + refundedCents === 1000n`.

#### Scenario: Final refund closes escrow when heldCents reaches zero
GIVEN a `'funded'` ledger with `principalCents: 1000n`, `heldCents: 600n`, `releasedCents: 400n`, `refundedCents: 0n`, `appliedEventIds: ['evt-1']`
WHEN `applyEscrowEvent(ledger, { eventId: 'evt-2', action: 'refund', amountCents: 600n })` is called
THEN it returns a new ledger with `heldCents: 0n`, `releasedCents: 400n`, `refundedCents: 600n`, `state: 'closed'`, `appliedEventIds: ['evt-1', 'evt-2']`, and `heldCents + releasedCents + refundedCents === 1000n`.

#### Scenario: Duplicate eventId returns ledger unchanged in any state
GIVEN a ledger in `'funded'`, `'frozen'`, or `'closed'` state whose `appliedEventIds` already contains `'evt-1'`
WHEN `applyEscrowEvent(ledger, { eventId: 'evt-1', action: 'release', amountCents: 99999n })` is called
THEN it returns the exact `ledger` unchanged without throwing.

#### Scenario: Freeze and unfreeze require zero amount and valid state
GIVEN a `'funded'` ledger
WHEN `applyEscrowEvent(ledger, { eventId: 'evt-f1', action: 'freeze', amountCents: 0n })` is called
THEN the returned ledger has `state: 'frozen'` and `appliedEventIds` includes `'evt-f1'`
WHEN `applyEscrowEvent(frozenLedger, { eventId: 'evt-u1', action: 'unfreeze', amountCents: 0n })` is called
THEN the returned ledger has `state: 'funded'` and `appliedEventIds` includes `'evt-u1'`.

#### Scenario: Non-zero freeze or unfreeze throws
GIVEN a `'funded'` or `'frozen'` ledger
WHEN `applyEscrowEvent` is called with `action: 'freeze'` or `'unfreeze'` and `amountCents: 1n`
THEN it throws an `Error`.

#### Scenario: Release or refund on frozen or closed ledger throws
GIVEN a ledger in `'frozen'` or `'closed'` state with `heldCents: 500n` (for `'frozen'`) or `0n` (for `'closed'`)
WHEN `applyEscrowEvent` is called with a new `eventId` and `action: 'release'` or `'refund'`
THEN it throws an `Error`.

#### Scenario: Out-of-range release or refund amount throws
GIVEN a `'funded'` ledger with `heldCents: 500n`
WHEN `applyEscrowEvent` is called with a new `eventId`, `action: 'release'` or `'refund'`, and `amountCents` equal to `0n`, `-10n`, or `501n`
THEN it throws an `Error`.
