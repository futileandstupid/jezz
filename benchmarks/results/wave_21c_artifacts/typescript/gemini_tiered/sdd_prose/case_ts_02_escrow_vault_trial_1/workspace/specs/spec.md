# Specification: Deterministic Escrow Ledger (`src/escrow.ts`)

## 1. Overview

This specification defines an immutable, deterministic, `bigint`-based escrow ledger module implemented in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts`, accompanied by a `node:test` unit test suite at `tests/escrow.test.ts`. The ledger tracks exact monetary amounts in integer cents (`bigint`), enforces strict state transitions across `funded`, `frozen`, and `closed` states, guarantees idempotent event processing by `eventId`, and conserves `principalCents` across all operations.

---

## 2. Public Module, Type, and Function Signatures

### Target Files
- Implementation: `src/escrow.ts`
- Test Suite: `tests/escrow.test.ts`

### Exported Contracts (`src/escrow.ts`)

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

### US-1: Open a Funded Escrow Account
**As a** marketplace payment orchestrator,  
**I want** to open an escrow ledger with a strictly positive `bigint` principal in cents,  
**so that** buyer funds are accurately recorded as held in a `funded` state without floating-point rounding errors.

### US-2: Release or Refund Funds with Strict Principal Conservation
**As a** settlement service,  
**I want** to apply partial or full `release` and `refund` events against a `funded` escrow ledger,  
**so that** payouts and refunds never exceed held funds, `principalCents` is strictly conserved, and the escrow transitions to `closed` if and only if `heldCents` reaches `0n`.

### US-3: Freeze and Unfreeze Disputed Escrows
**As a** trust-and-safety dispute handler,  
**I want** to `freeze` a `funded` escrow and later `unfreeze` it back to `funded` using zero-amount events,  
**so that** fund movement is blocked during active disputes and safely resumed once resolved.

### US-4: Idempotent Event Replay
**As an** event-driven message consumer,  
**I want** duplicate `EscrowEvent` deliveries sharing an already-applied `eventId` to return the ledger unchanged in any state (`funded`, `frozen`, or `closed`),  
**so that** at-least-once webhook or queue retries never double-spend or trigger spurious errors.

### US-5: Strict Type Safety & Verification
**As a** platform engineer,  
**I want** Node-native TypeScript (`erasableSyntaxOnly`) with explicit `readonly` types, zero `any` usage, and comprehensive `node:test` coverage,  
**so that** the module compiles cleanly without non-erasable syntax and all invariants are regression-tested.

---

## 4. EARS Requirements

### 4.1 Ledger Creation (`openEscrow`)
- **REQ-01**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
- **REQ-02**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n` (zero or negative), THE SYSTEM SHALL throw a descriptive `Error`.

### 4.2 Idempotency & Immutability (`applyEscrowEvent`)
- **REQ-03**: WHEN `applyEscrowEvent(ledger, event)` is called and `ledger.appliedEventIds` already contains `event.eventId`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`) and without throwing.
- **REQ-04**: WHEN `applyEscrowEvent(ledger, event)` is called with an empty `event.eventId` (length `0`) that is not already in `ledger.appliedEventIds`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-05**: WHEN `applyEscrowEvent(ledger, event)` applies a new valid event, THE SYSTEM SHALL return a new `EscrowLedger` instance with a new `appliedEventIds` array containing all prior IDs followed by `event.eventId`, without mutating the input `ledger` or its `appliedEventIds`.

### 4.3 Freeze and Unfreeze Transitions
- **REQ-06**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId` and `event.action === 'freeze'` or `event.action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-07**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, unchanged balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-08**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'freeze'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-09**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, unchanged balances, and `event.eventId` appended to `appliedEventIds`.
- **REQ-10**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'unfreeze'`, and `ledger.state !== 'frozen'` (`'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release and Refund Transitions
- **REQ-11**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'release'` or `event.action === 'refund'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-12**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'release'` or `event.action === 'refund'`, `ledger.state === 'funded'`, and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-13**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL decrease `heldCents` by `event.amountCents`, increase `releasedCents` by `event.amountCents`, keep `refundedCents` and `principalCents` unchanged, set `state` to `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`), and append `event.eventId` to `appliedEventIds`.
- **REQ-14**: WHEN `applyEscrowEvent(ledger, event)` is called with a new `eventId`, `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL decrease `heldCents` by `event.amountCents`, increase `refundedCents` by `event.amountCents`, keep `releasedCents` and `principalCents` unchanged, set `state` to `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`), and append `event.eventId` to `appliedEventIds`.

### 4.5 Invariants & Non-Functional Requirements
- **REQ-15**: THE SYSTEM SHALL strictly conserve principal across every returned `EscrowLedger` such that `heldCents + releasedCents + refundedCents === principalCents`, with `heldCents >= 0n`, `releasedCents >= 0n`, `refundedCents >= 0n`, and `principalCents > 0n`.
- **REQ-16**: THE SYSTEM SHALL ensure `ledger.state === 'closed'` holds if and only if `ledger.heldCents === 0n`.
- **REQ-17**: THE SYSTEM SHALL use exact `bigint` integer arithmetic exclusively for all cent values and SHALL NOT use floating-point (`number`) arithmetic.
- **REQ-18**: THE SYSTEM SHALL target Node-native TypeScript (`erasableSyntaxOnly`) with explicit parameter types, explicit return types, `readonly` interfaces, no `any`, and a `node:test` suite in `tests/escrow.test.ts`.

---

## 5. State Transition Summary

| Current State | Action | Preconditions (for non-duplicate `eventId`) | Next State | Balance Effect |
|---|---|---|---|---|
| Any (`funded` / `frozen` / `closed`) | Any | `eventId` already in `appliedEventIds` | Unchanged | Unchanged (returns `ledger`) |
| `funded` | `release` | `1n <= amountCents <= heldCents` | `closed` iff `heldCents - amountCents === 0n`, else `funded` | `heldCents -= amountCents`, `releasedCents += amountCents` |
| `funded` | `refund` | `1n <= amountCents <= heldCents` | `closed` iff `heldCents - amountCents === 0n`, else `funded` | `heldCents -= amountCents`, `refundedCents += amountCents` |
| `funded` | `freeze` | `amountCents === 0n` | `frozen` | None |
| `funded` | `unfreeze` | Invalid transition | Throws `Error` | N/A |
| `frozen` | `unfreeze` | `amountCents === 0n` | `funded` | None |
| `frozen` | `freeze` / `release` / `refund` | Invalid transition | Throws `Error` | N/A |
| `closed` | Any new `eventId` | Terminal state | Throws `Error` | N/A |

---

## 6. Acceptance Scenarios

#### Scenario: Open escrow with positive principal
- **GIVEN** a valid principal amount of `10000n` cents
- **WHEN** `openEscrow(10000n)` is invoked
- **THEN** the returned ledger has `principalCents: 10000n`, `heldCents: 10000n`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`

#### Scenario: Reject non-positive principal on openEscrow
- **GIVEN** an invalid principal of `0n` or `-500n`
- **WHEN** `openEscrow(0n)` or `openEscrow(-500n)` is invoked
- **THEN** the function throws a descriptive `Error`

#### Scenario: Partial release keeps ledger funded and conserves principal
- **GIVEN** a `funded` ledger opened with `1000n` cents
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-1', action: 'release', amountCents: 400n })` is invoked
- **THEN** the returned ledger has `heldCents: 600n`, `releasedCents: 400n`, `refundedCents: 0n`, `principalCents: 1000n`, `state: 'funded'`, `appliedEventIds: ['evt-1']`, and the original ledger remains unchanged

#### Scenario: Partial refund followed by remaining release closes ledger
- **GIVEN** a `funded` ledger opened with `1000n` cents after a `refund` of `300n` (`evt-1`)
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-2', action: 'release', amountCents: 700n })` is invoked
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 700n`, `refundedCents: 300n`, `principalCents: 1000n`, `state: 'closed'`, and `appliedEventIds: ['evt-1', 'evt-2']`

#### Scenario: Full refund closes ledger immediately
- **GIVEN** a `funded` ledger opened with `500n` cents
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-refund-all', action: 'refund', amountCents: 500n })` is invoked
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 0n`, `refundedCents: 500n`, `state: 'closed'`, and `appliedEventIds: ['evt-refund-all']`

#### Scenario: Reject release or refund with out-of-range amount
- **GIVEN** a `funded` ledger with `heldCents: 500n`
- **WHEN** `applyEscrowEvent` is invoked with `action: 'release'` or `'refund'` and `amountCents` equal to `0n`, `-1n`, or `501n`
- **THEN** the function throws a descriptive `Error`

#### Scenario: Freeze and unfreeze a funded ledger
- **GIVEN** a `funded` ledger with `heldCents: 1000n`
- **WHEN** `applyEscrowEvent` is invoked with `{ eventId: 'evt-f1', action: 'freeze', amountCents: 0n }` followed by `{ eventId: 'evt-u1', action: 'unfreeze', amountCents: 0n }`
- **THEN** the first call produces `state: 'frozen'` with unchanged balances and `appliedEventIds: ['evt-f1']`, and the second call produces `state: 'funded'` with unchanged balances and `appliedEventIds: ['evt-f1', 'evt-u1']`

#### Scenario: Reject non-zero amount on freeze or unfreeze
- **GIVEN** a `funded` ledger (for `freeze`) or a `frozen` ledger (for `unfreeze`)
- **WHEN** `applyEscrowEvent` is invoked with `amountCents: 1n` or `-1n`
- **THEN** the function throws a descriptive `Error`

#### Scenario: Reject release, refund, or double freeze while frozen
- **GIVEN** a `frozen` ledger with `heldCents: 1000n`
- **WHEN** `applyEscrowEvent` is invoked with a new `eventId` and `action` of `'release'`, `'refund'`, or `'freeze'`
- **THEN** the function throws a descriptive `Error`

#### Scenario: Reject unfreeze when ledger is funded
- **GIVEN** a `funded` ledger
- **WHEN** `applyEscrowEvent` is invoked with `{ eventId: 'evt-u', action: 'unfreeze', amountCents: 0n }`
- **THEN** the function throws a descriptive `Error`

#### Scenario: Reject any new event when ledger is closed
- **GIVEN** a `closed` ledger with `heldCents: 0n`
- **WHEN** `applyEscrowEvent` is invoked with a new `eventId` and any action (`'release'`, `'refund'`, `'freeze'`, `'unfreeze'`)
- **THEN** the function throws a descriptive `Error`

#### Scenario: Duplicate eventId returns ledger unchanged in funded, frozen, and closed states
- **GIVEN** a ledger whose `appliedEventIds` contains `'evt-1'` while in `'funded'`, `'frozen'`, or `'closed'` state
- **WHEN** `applyEscrowEvent` is invoked again with `eventId: 'evt-1'`
- **THEN** the function returns the exact `ledger` unchanged without throwing and without modifying balances, state, or `appliedEventIds`
