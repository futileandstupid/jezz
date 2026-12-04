# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

Implement an immutable, exact-integer (`bigint`) escrow ledger module in Node-native TypeScript (`erasableSyntaxOnly`, no `any`) at `src/escrow.ts`, accompanied by a `node:test` verification suite at `tests/escrow.test.ts`. The ledger tracks a funded principal in integer cents, supports idempotent event application (`release`, `refund`, `freeze`, `unfreeze`), enforces state transition guards, and strictly conserves `principalCents` across all operations.

## 2. Public Module & Type Signatures

Target files:
- Implementation: `src/escrow.ts`
- Test suite: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)

Exact exported contract for `src/escrow.ts`:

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

TypeScript & Governance Constraints:
- Must compile cleanly under Node-native TypeScript (`erasableSyntaxOnly`): use `type` aliases and `interface` declarations with `readonly` properties; do not use `enum`, namespaces, parameter properties, or `any`.
- All monetary arithmetic must use `bigint` exclusively; floating-point `number` arithmetic is prohibited.
- All state transitions must be pure and immutable (never mutate input `ledger` or `ledger.appliedEventIds`).

## 3. Persona User Stories

- **US-1 (Escrow Initialization)**: As a **payment platform operator**, I want to open an escrow ledger with a strictly positive `bigint` principal in cents, so that funds are held safely in the `'funded'` state with an exact initial balance.
- **US-2 (Partial & Full Releases/Refunds)**: As a **marketplace settlement service**, I want to apply `'release'` and `'refund'` events against a `'funded'` escrow, so that held funds can be disbursed to the payee or returned to the payer while automatically closing the escrow once `heldCents` reaches `0n`.
- **US-3 (Dispute Freeze & Unfreeze)**: As a **compliance and dispute agent**, I want to `'freeze'` a `'funded'` escrow and later `'unfreeze'` a `'frozen'` escrow with `amountCents === 0n`, so that disputed funds cannot be released or refunded until the hold is lifted.
- **US-4 (Idempotent Event Delivery)**: As a **distributed event consumer**, I want duplicate `eventId` deliveries to return the existing ledger unchanged regardless of current escrow state, so that at-least-once message retries never double-disburse funds or raise spurious errors.
- **US-5 (Financial Conservation & Auditability)**: As a **financial auditor**, I want every ledger snapshot to be immutable, record all applied `eventId`s in order, and strictly satisfy `heldCents + releasedCents + refundedCents === principalCents`, so that no cent is ever created or lost.

## 4. EARS Requirements

### 4.1 Escrow Opening (`openEscrow`)
- **REQ-01**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return an `EscrowLedger` with `principalCents`, `heldCents` equal to `principalCents`, `releasedCents` equal to `0n`, `refundedCents` equal to `0n`, `state` equal to `'funded'`, and `appliedEventIds` equal to an empty array `[]`.
- **REQ-02**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.

### 4.2 Idempotency (`applyEscrowEvent`)
- **REQ-03**: WHEN `applyEscrowEvent(ledger, event)` is called with an `event.eventId` that is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged without throwing, regardless of whether `ledger.state` is `'funded'`, `'frozen'`, or `'closed'`.

### 4.3 Freeze & Unfreeze Actions (`applyEscrowEvent`)
- **REQ-04**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId` and `event.action` equal to `'freeze'` or `'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-05**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, unchanged balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-06**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'freeze'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-07**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, unchanged balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-08**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'unfreeze'`, and `ledger.state !== 'frozen'` (`'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release & Refund Actions (`applyEscrowEvent`)
- **REQ-09**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action` equal to `'release'` or `'refund'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-10**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action` equal to `'release'` or `'refund'`, and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-11**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents = ledger.heldCents - event.amountCents`, `releasedCents = ledger.releasedCents + event.amountCents`, `refundedCents = ledger.refundedCents`, `state = nextHeldCents === 0n ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.
- **REQ-12**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents = ledger.heldCents - event.amountCents`, `refundedCents = ledger.refundedCents + event.amountCents`, `releasedCents = ledger.releasedCents`, `state = nextHeldCents === 0n ? 'closed' : 'funded'`, and `event.eventId` appended to `appliedEventIds`.

### 4.5 Invariants & Immutability
- **REQ-13**: WHILE any `EscrowLedger` exists after `openEscrow` or `applyEscrowEvent`, THE SYSTEM SHALL strictly maintain `ledger.heldCents + ledger.releasedCents + ledger.refundedCents === ledger.principalCents` and `ledger.state === 'closed'` if and only if `ledger.heldCents === 0n`.
- **REQ-14**: WHEN `applyEscrowEvent(ledger, event)` produces an updated ledger, THE SYSTEM SHALL NOT mutate the input `ledger` object or its `appliedEventIds` array.

## 5. State Transition Summary

| Current State | Action | Amount Constraint | Resulting State | Balance Change |
| --- | --- | --- | --- | --- |
| Any | Any (duplicate `eventId`) | Ignored (returns unchanged) | Unchanged | Unchanged |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `releasedCents += amountCents` |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `refundedCents += amountCents` |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Unchanged |
| `'funded'` | `'unfreeze'` | N/A | Throws `Error` | N/A |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Unchanged |
| `'frozen'` | `'freeze'` / `'release'` / `'refund'` | N/A | Throws `Error` | N/A |
| `'closed'` | Any non-duplicate action | N/A | Throws `Error` | N/A |

## 6. Acceptance Scenarios

#### Scenario: Open escrow with a positive principal
- **GIVEN** a positive principal of `10_000n` cents
- **WHEN** `openEscrow(10_000n)` is called
- **THEN** it returns `{ principalCents: 10_000n, heldCents: 10_000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal of `0n` or `-500n` cents
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws a descriptive `Error`

#### Scenario: Partial release keeps escrow funded and conserves principal
- **GIVEN** a `'funded'` ledger opened with `10_000n` cents
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'rel-1', action: 'release', amountCents: 4_000n })` is called
- **THEN** the returned ledger has `heldCents: 6_000n`, `releasedCents: 4_000n`, `refundedCents: 0n`, `state: 'funded'`, `appliedEventIds: ['rel-1']`, and `heldCents + releasedCents + refundedCents === principalCents`
- **AND** the original `ledger` and its `appliedEventIds` remain unchanged

#### Scenario: Full release transitions escrow to closed
- **GIVEN** a `'funded'` ledger with `heldCents: 6_000n` and `releasedCents: 4_000n`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'rel-2', action: 'release', amountCents: 6_000n })` is called
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 10_000n`, `refundedCents: 0n`, `state: 'closed'`, and `appliedEventIds` ends with `'rel-2'`

#### Scenario: Mixed partial release and full remaining refund closes escrow
- **GIVEN** a `'funded'` ledger opened with `5_000n` cents after a `'release'` of `2_000n` cents
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'ref-1', action: 'refund', amountCents: 3_000n })` is called
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 2_000n`, `refundedCents: 3_000n`, `state: 'closed'`, and conserves `5_000n` cents

#### Scenario: Reject release or refund with out-of-range amount
- **GIVEN** a `'funded'` ledger with `heldCents: 5_000n`
- **WHEN** `applyEscrowEvent` is called with `'release'` or `'refund'` and `amountCents` of `0n`, `-1n`, or `5_001n`
- **THEN** it throws a descriptive `Error`

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a `'funded'` ledger opened with `5_000n` cents
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'frz-1', action: 'freeze', amountCents: 0n }`
- **THEN** the returned ledger has `state: 'frozen'`, `heldCents: 5_000n`, and `appliedEventIds: ['frz-1']`
- **WHEN** `applyEscrowEvent` is then called with `{ eventId: 'unfrz-1', action: 'unfreeze', amountCents: 0n }`
- **THEN** the returned ledger has `state: 'funded'`, `heldCents: 5_000n`, and `appliedEventIds: ['frz-1', 'unfrz-1']`

#### Scenario: Reject freeze or unfreeze with non-zero amount
- **GIVEN** a `'funded'` ledger (for `'freeze'`) or `'frozen'` ledger (for `'unfreeze'`)
- **WHEN** `applyEscrowEvent` is called with `amountCents: 1n` or `amountCents: -1n`
- **THEN** it throws a descriptive `Error`

#### Scenario: Reject release, refund, or freeze while frozen
- **GIVEN** a `'frozen'` ledger with `heldCents: 5_000n`
- **WHEN** `applyEscrowEvent` is called with a non-duplicate `'release'`, `'refund'`, or `'freeze'` event
- **THEN** it throws a descriptive `Error`

#### Scenario: Reject unfreeze while funded and reject all new events while closed
- **GIVEN** a `'funded'` ledger
- **WHEN** `applyEscrowEvent` is called with a non-duplicate `'unfreeze'` event
- **THEN** it throws a descriptive `Error`
- **GIVEN** a `'closed'` ledger
- **WHEN** `applyEscrowEvent` is called with any non-duplicate `'release'`, `'refund'`, `'freeze'`, or `'unfreeze'` event
- **THEN** it throws a descriptive `Error`

#### Scenario: Duplicate eventId returns ledger unchanged in funded, frozen, and closed states
- **GIVEN** a ledger in `'funded'`, `'frozen'`, or `'closed'` state whose `appliedEventIds` already contains `'evt-dup'`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-dup', action: 'release', amountCents: 100n })` is called
- **THEN** it returns `ledger` unchanged (identical balances, state, and `appliedEventIds`) without throwing
