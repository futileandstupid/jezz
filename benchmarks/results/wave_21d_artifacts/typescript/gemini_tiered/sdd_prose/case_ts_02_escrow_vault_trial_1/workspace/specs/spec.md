# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines an immutable, idempotent, exact-arithmetic escrow ledger implemented in Node-native TypeScript (`erasableSyntaxOnly`) in `src/escrow.ts` with corresponding `node:test` verification in `tests/escrow.test.ts`.

The escrow ledger manages a positive principal amount denominated in integer cents (`bigint`) across three lifecycle states (`'funded'`, `'frozen'`, `'closed'`) and four event actions (`'release'`, `'refund'`, `'freeze'`, `'unfreeze'`), guaranteeing strict conservation of funds and idempotent event replay.

---

## 2. Public Module & API Contract

### Target Files
- Implementation: `src/escrow.ts`
- Test suite: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)

### Exported Types & Interfaces (`src/escrow.ts`)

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

### Exported Functions (`src/escrow.ts`)

```ts
export function openEscrow(principalCents: bigint): EscrowLedger;

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger;
```

---

## 3. Persona User Stories

### US-1: Open a Funded Escrow Account
**As a** settlement platform operator,  
**I want** to initialize a new escrow ledger with a strictly positive principal in integer cents (`bigint`),  
**so that** funds are accurately tracked from creation without floating-point rounding errors.

### US-2: Release or Refund Held Funds
**As a** disbursement service,  
**I want** to apply partial or full `'release'` and `'refund'` events to a funded escrow ledger,  
**so that** beneficiaries and payers receive exact cent disbursements and the escrow automatically closes once the held balance reaches zero.

### US-3: Freeze and Unfreeze During Disputes
**As a** compliance and dispute officer,  
**I want** to `'freeze'` a funded escrow to block disbursements and `'unfreeze'` it when the dispute is resolved,  
**so that** funds cannot be released or refunded while a hold is active.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,  
**I want** duplicate events with an already-applied `eventId` to return the ledger unchanged regardless of its current state,  
**so that** at-least-once message delivery never double-disburses funds or fails on retries.

### US-5: Strict Invariant & Error Enforcement
**As a** financial auditor,  
**I want** invalid amounts, illegal state transitions, and non-positive principals to fail immediately with descriptive errors without mutating existing ledger snapshots,  
**so that** `principalCents === heldCents + releasedCents + refundedCents` holds unconditionally.

---

## 4. EARS Requirements

### 4.1 Escrow Initialization (`openEscrow`)
- **REQ-OPEN-01**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
- **REQ-OPEN-02**: IF `principalCents <= 0n` (zero or negative), THEN THE SYSTEM SHALL throw a descriptive `Error` (or `RangeError`) and SHALL NOT create a ledger.

### 4.2 Idempotency (`applyEscrowEvent`)
- **REQ-IDEM-01**: WHEN `applyEscrowEvent(ledger, event)` is called and `ledger.appliedEventIds` already contains `event.eventId`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`) and regardless of `event.action` or `event.amountCents`.

### 4.3 Freeze & Unfreeze Transitions (`applyEscrowEvent`)
- **REQ-FREEZE-01**: WHEN `applyEscrowEvent` receives a non-duplicate event with `action === 'freeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-FREEZE-02**: WHEN `applyEscrowEvent` receives a non-duplicate event with `action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, all cent fields unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-FREEZE-03**: IF `applyEscrowEvent` receives a non-duplicate event with `action === 'freeze'` while `ledger.state` is `'frozen'` or `'closed'`, THEN THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-UNFREEZE-01**: WHEN `applyEscrowEvent` receives a non-duplicate event with `action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-UNFREEZE-02**: WHEN `applyEscrowEvent` receives a non-duplicate event with `action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, all cent fields unchanged, and `event.eventId` appended to `appliedEventIds`.
- **REQ-UNFREEZE-03**: IF `applyEscrowEvent` receives a non-duplicate event with `action === 'unfreeze'` while `ledger.state` is `'funded'` or `'closed'`, THEN THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release & Refund Disbursements (`applyEscrowEvent`)
- **REQ-DISB-01**: IF `applyEscrowEvent` receives a non-duplicate event with `action === 'release'` or `action === 'refund'` while `ledger.state` is `'frozen'` or `'closed'`, THEN THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-DISB-02**: IF `applyEscrowEvent` receives a non-duplicate event with `action === 'release'` or `action === 'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THEN THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-DISB-03**: WHEN `applyEscrowEvent` receives a non-duplicate event with `action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `releasedCents: ledger.releasedCents + event.amountCents`, `refundedCents: ledger.refundedCents`, `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`, and `state: (ledger.heldCents - event.amountCents === 0n ? 'closed' : 'funded')`.
- **REQ-DISB-04**: WHEN `applyEscrowEvent` receives a non-duplicate event with `action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents: ledger.heldCents - event.amountCents`, `releasedCents: ledger.releasedCents`, `refundedCents: ledger.refundedCents + event.amountCents`, `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`, and `state: (ledger.heldCents - event.amountCents === 0n ? 'closed' : 'funded')`.

### 4.5 Invariants, Arithmetic, & Non-Functional Requirements
- **REQ-INV-01**: THE SYSTEM SHALL conserve `principalCents` after every valid operation such that `heldCents + releasedCents + refundedCents === principalCents`.
- **REQ-INV-02**: THE SYSTEM SHALL perform all monetary calculations exclusively using exact `bigint` arithmetic and SHALL NOT use JavaScript `number` floating-point arithmetic for cent values.
- **REQ-INV-03**: THE SYSTEM SHALL treat `EscrowLedger` and `EscrowEvent` as immutable; `applyEscrowEvent` SHALL NOT mutate the input `ledger` or its `appliedEventIds` array.
- **REQ-TS-01**: THE SYSTEM SHALL conform to Node-native TypeScript (`erasableSyntaxOnly`), explicitly annotating all parameters, return types, and `readonly` interface properties without using `any`.
- **REQ-ARCH-01**: THE SYSTEM SHALL dispatch action handlers via a cohesive lookup table keyed by `ActionKind` rather than an unstructured `if/else` chain.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a positive principal amount of `10000n` cents
- **WHEN** `openEscrow(10000n)` is called
- **THEN** it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`

#### Scenario: Reject non-positive principal on openEscrow
- **GIVEN** a principal amount of `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws a descriptive `Error`

#### Scenario: Partial release keeps escrow funded and conserves principal
- **GIVEN** a funded escrow ledger with `principalCents: 10000n` and `heldCents: 10000n`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'rel-1', action: 'release', amountCents: 4000n })` is called
- **THEN** the returned ledger has `heldCents: 6000n`, `releasedCents: 4000n`, `refundedCents: 0n`, `state: 'funded'`, `appliedEventIds: ['rel-1']`
- **AND** `heldCents + releasedCents + refundedCents === 10000n`
- **AND** the original `ledger` object and its `appliedEventIds` remain unchanged

#### Scenario: Partial refund followed by remaining release closes escrow
- **GIVEN** a funded escrow ledger with `principalCents: 10000n`, `heldCents: 6000n`, `releasedCents: 4000n`, `refundedCents: 0n`, `appliedEventIds: ['rel-1']`
- **WHEN** `{ eventId: 'ref-1', action: 'refund', amountCents: 2500n }` is applied, followed by `{ eventId: 'rel-2', action: 'release', amountCents: 3500n }`
- **THEN** after `'ref-1'`, `heldCents` is `3500n`, `refundedCents` is `2500n`, and `state` is `'funded'`
- **AND** after `'rel-2'`, `heldCents` is `0n`, `releasedCents` is `7500n`, `refundedCents` is `2500n`, `state` is `'closed'`, and `appliedEventIds` is `['rel-1', 'ref-1', 'rel-2']`
- **AND** `0n + 7500n + 2500n === 10000n`

#### Scenario: Full single-step refund closes escrow immediately
- **GIVEN** a funded escrow ledger with `principalCents: 5000n` and `heldCents: 5000n`
- **WHEN** `{ eventId: 'ref-all', action: 'refund', amountCents: 5000n }` is applied
- **THEN** the returned ledger has `heldCents: 0n`, `refundedCents: 5000n`, `releasedCents: 0n`, `state: 'closed'`, and `appliedEventIds: ['ref-all']`

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a funded escrow ledger with `heldCents: 10000n`
- **WHEN** `{ eventId: 'frz-1', action: 'freeze', amountCents: 0n }` is applied
- **THEN** the returned ledger has `state: 'frozen'`, `heldCents: 10000n`, and `appliedEventIds: ['frz-1']`
- **WHEN** `{ eventId: 'unfrz-1', action: 'unfreeze', amountCents: 0n }` is subsequently applied
- **THEN** the returned ledger has `state: 'funded'`, `heldCents: 10000n`, and `appliedEventIds: ['frz-1', 'unfrz-1']`

#### Scenario: Reject freeze or unfreeze with non-zero amountCents
- **GIVEN** a funded escrow ledger (for `'freeze'`) or a frozen escrow ledger (for `'unfreeze'`)
- **WHEN** `applyEscrowEvent` is called with `amountCents: 1n` or `amountCents: -1n`
- **THEN** it throws a descriptive `Error`

#### Scenario: Reject illegal state transitions for freeze and unfreeze
- **GIVEN** a frozen escrow ledger
- **WHEN** a new `'freeze'` event with `amountCents: 0n` is applied
- **THEN** it throws a descriptive `Error`
- **GIVEN** a funded escrow ledger
- **WHEN** a new `'unfreeze'` event with `amountCents: 0n` is applied
- **THEN** it throws a descriptive `Error`
- **GIVEN** a closed escrow ledger
- **WHEN** a new `'freeze'` or `'unfreeze'` event with `amountCents: 0n` is applied
- **THEN** it throws a descriptive `Error`

#### Scenario: Reject release or refund when escrow is frozen or closed
- **GIVEN** an escrow ledger in `'frozen'` or `'closed'` state
- **WHEN** a new `'release'` or `'refund'` event with `amountCents: 100n` is applied
- **THEN** it throws a descriptive `Error`

#### Scenario: Reject release or refund with out-of-range amountCents
- **GIVEN** a funded escrow ledger with `heldCents: 1000n`
- **WHEN** a new `'release'` or `'refund'` event is applied with `amountCents: 0n`, `-10n`, or `1001n`
- **THEN** it throws a descriptive `Error`

#### Scenario: Duplicate eventId is idempotent in funded, frozen, and closed states
- **GIVEN** an escrow ledger that has already applied `'evt-1'` and is currently in `'funded'`, `'frozen'`, or `'closed'` state
- **WHEN** `applyEscrowEvent` is called again with `eventId: 'evt-1'`
- **THEN** it returns the exact `ledger` unchanged without throwing and without appending `'evt-1'` again

---

## 6. Verification Strategy

`tests/escrow.test.ts` shall use `node:test` (`describe`, `it`) and `node:assert/strict` to verify:
1. `openEscrow` valid initialization and error handling for `0n` and negative principals.
2. Partial and full `'release'` and `'refund'` flows, verifying state transitions to `'closed'` iff `heldCents === 0n` and conservation of `principalCents` (including large `bigint` values exceeding `Number.MAX_SAFE_INTEGER`).
3. `'freeze'` and `'unfreeze'` transitions, non-zero amount rejections, and invalid state rejections.
4. Rejection of `'release'` and `'refund'` in `'frozen'` and `'closed'` states and for `amountCents <= 0n` or `amountCents > heldCents`.
5. Duplicate `eventId` idempotency across `'funded'`, `'frozen'`, and `'closed'` states.
6. Non-mutation of input `EscrowLedger` and `appliedEventIds`.
