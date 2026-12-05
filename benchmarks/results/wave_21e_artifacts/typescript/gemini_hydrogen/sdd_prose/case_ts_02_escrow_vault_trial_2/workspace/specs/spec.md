# Specification: Escrow Ledger (`src/escrow.ts`)

## 1. Overview

Implement a Node-native TypeScript (`erasableSyntaxOnly`) immutable escrow ledger module at `src/escrow.ts` with a corresponding `node:test` verification suite at `tests/escrow.test.ts`. The module models an escrow account using exact `bigint` cent arithmetic so `principalCents` is strictly conserved across all valid state transitions and idempotent event applications.

---

## 2. Public Module & API Signatures (`src/escrow.ts`)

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

- **US-1 (Escrow Initiator / Platform):** As a payment platform, I want to open an escrow ledger with a strictly positive `bigint` principal in cents, so that funds are held safely with exact integer accounting from the start.
- **US-2 (Settlement Service):** As a settlement service, I want to release or refund partial or full held amounts while in the `funded` state, so that funds are distributed accurately and the escrow closes automatically once `heldCents` reaches `0n`.
- **US-3 (Risk & Compliance Officer):** As a compliance officer, I want to freeze and unfreeze a funded escrow with zero-cent control events, so that disbursements and refunds are blocked during a dispute and can resume once resolved.
- **US-4 (Event Consumer / Webhook Handler):** As an event consumer, I want duplicate `eventId` deliveries to be idempotent in every state, so that retries never double-count funds or fail spuriously.

---

## 4. EARS Requirements

### 4.1 Escrow Creation (`openEscrow`)
- **REQ-1.1:** WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-1.2:** WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return an `EscrowLedger` with `principalCents`, `heldCents === principalCents`, `releasedCents === 0n`, `refundedCents === 0n`, `state === 'funded'`, and `appliedEventIds === []`.

### 4.2 Idempotent Event Handling (`applyEscrowEvent`)
- **REQ-2.1:** WHEN `applyEscrowEvent(ledger, event)` is called and `event.eventId` is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`) or `event` payload.
- **REQ-2.2:** WHEN `applyEscrowEvent(ledger, event)` applies a new valid event, THE SYSTEM SHALL return a new `EscrowLedger` containing `event.eventId` appended to `appliedEventIds` without mutating the input `ledger`.

### 4.3 Freeze & Unfreeze Controls
- **REQ-3.1:** WHEN `event.action` is `'freeze'` or `'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.2:** WHEN `event.action` is `'freeze'` with `event.amountCents === 0n` and `ledger.state === 'funded'`, THE SYSTEM SHALL transition `state` to `'frozen'` while keeping all cent balances unchanged.
- **REQ-3.3:** WHEN `event.action` is `'freeze'` and `ledger.state !== 'funded'`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.4:** WHEN `event.action` is `'unfreeze'` with `event.amountCents === 0n` and `ledger.state === 'frozen'`, THE SYSTEM SHALL transition `state` to `'funded'` while keeping all cent balances unchanged.
- **REQ-3.5:** WHEN `event.action` is `'unfreeze'` and `ledger.state !== 'frozen'`, THE SYSTEM SHALL throw a descriptive `Error`.

### 4.4 Release & Refund Disbursements
- **REQ-4.1:** WHEN `event.action` is `'release'` or `'refund'` and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.2:** WHEN `event.action` is `'release'` or `'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.3:** WHEN `event.action` is `'release'` on a `'funded'` ledger with `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL subtract `event.amountCents` from `heldCents` and add `event.amountCents` to `releasedCents`.
- **REQ-4.4:** WHEN `event.action` is `'refund'` on a `'funded'` ledger with `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL subtract `event.amountCents` from `heldCents` and add `event.amountCents` to `refundedCents`.
- **REQ-4.5:** WHEN a `'release'` or `'refund'` reduces `heldCents` to `0n`, THE SYSTEM SHALL set `state` to `'closed'`; OTHERWISE THE SYSTEM SHALL keep `state` as `'funded'`.

### 4.5 Conservation Invariant
- **REQ-5.1:** FOR EVERY returned `EscrowLedger`, THE SYSTEM SHALL strictly conserve `principalCents` such that `heldCents + releasedCents + refundedCents === principalCents`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a positive principal amount `10_000n`
- **WHEN** `openEscrow(10_000n)` is invoked
- **THEN** the returned `EscrowLedger` has `principalCents: 10_000n`, `heldCents: 10_000n`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is invoked
- **THEN** an `Error` is thrown.

#### Scenario: Partial release followed by remaining refund closes escrow
- **GIVEN** a `'funded'` ledger with `principalCents: 10_000n` and `heldCents: 10_000n`
- **WHEN** `'release'` with `amountCents: 6_000n` (`eventId: 'e1'`) is applied, followed by `'refund'` with `amountCents: 4_000n` (`eventId: 'e2'`)
- **THEN** after `'e1'`, `heldCents === 4_000n`, `releasedCents === 6_000n`, `refundedCents === 0n`, `state === 'funded'`; after `'e2'`, `heldCents === 0n`, `releasedCents === 6_000n`, `refundedCents === 4_000n`, `state === 'closed'`, and `appliedEventIds` equals `['e1', 'e2']`.

#### Scenario: Freeze blocks release and refund until unfrozen
- **GIVEN** a `'funded'` ledger with `heldCents: 5_000n`
- **WHEN** `'freeze'` (`amountCents: 0n`, `eventId: 'f1'`) is applied
- **THEN** `state` becomes `'frozen'`, attempting `'release'` or `'refund'` throws an `Error`, and applying `'unfreeze'` (`amountCents: 0n`, `eventId: 'u1'`) restores `state` to `'funded'`.

#### Scenario: Reject non-zero amount on freeze or unfreeze
- **GIVEN** a `'funded'` or `'frozen'` ledger
- **WHEN** `'freeze'` or `'unfreeze'` is applied with `amountCents: 1n`
- **THEN** an `Error` is thrown.

#### Scenario: Reject out-of-bounds release or refund amounts
- **GIVEN** a `'funded'` ledger with `heldCents: 5_000n`
- **WHEN** `'release'` or `'refund'` is applied with `amountCents: 0n`, `-1n`, or `5_001n`
- **THEN** an `Error` is thrown.

#### Scenario: Duplicate eventId is idempotent in any state
- **GIVEN** a ledger in `'funded'`, `'frozen'`, or `'closed'` state whose `appliedEventIds` already contains `'e1'`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'e1', action: 'release', amountCents: 999_999n })` is called
- **THEN** `ledger` is returned unchanged without throwing an error.
