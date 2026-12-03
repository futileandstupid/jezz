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

type ActionHandler = (
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
) => EscrowLedger;

function assertExpectedState(
  ledger: EscrowLedger,
  expected: EscrowState,
  action: ActionKind,
): void {
  if (ledger.state !== expected) {
    throw new Error(
      `Cannot apply '${action}' in state '${ledger.state}'; expected '${expected}'`,
    );
  }
}

function assertZeroAmount(amountCents: bigint, action: ActionKind): void {
  if (amountCents !== 0n) {
    throw new Error(
      `Action '${action}' requires amountCents to be 0n, received ${amountCents.toString()}n`,
    );
  }
}

function assertTransferAmount(
  amountCents: bigint,
  heldCents: bigint,
  action: ActionKind,
): void {
  if (amountCents < 1n) {
    throw new Error(
      `Action '${action}' requires amountCents >= 1n, received ${amountCents.toString()}n`,
    );
  }
  if (amountCents > heldCents) {
    throw new Error(
      `Action '${action}' amount ${amountCents.toString()}n exceeds held balance ${heldCents.toString()}n`,
    );
  }
}

function applyTransfer(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
  kind: 'release' | 'refund',
): EscrowLedger {
  assertExpectedState(ledger, 'funded', kind);
  assertTransferAmount(event.amountCents, ledger.heldCents, kind);

  const heldCents: bigint = ledger.heldCents - event.amountCents;
  const releasedCents: bigint =
    kind === 'release'
      ? ledger.releasedCents + event.amountCents
      : ledger.releasedCents;
  const refundedCents: bigint =
    kind === 'refund'
      ? ledger.refundedCents + event.amountCents
      : ledger.refundedCents;
  const state: EscrowState = heldCents === 0n ? 'closed' : 'funded';

  return {
    principalCents: ledger.principalCents,
    heldCents,
    releasedCents,
    refundedCents,
    state,
    appliedEventIds: nextEventIds,
  };
}

function handleRelease(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
): EscrowLedger {
  return applyTransfer(ledger, event, nextEventIds, 'release');
}

function handleRefund(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
): EscrowLedger {
  return applyTransfer(ledger, event, nextEventIds, 'refund');
}

function handleFreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
): EscrowLedger {
  assertExpectedState(ledger, 'funded', 'freeze');
  assertZeroAmount(event.amountCents, 'freeze');
  return {
    ...ledger,
    state: 'frozen',
    appliedEventIds: nextEventIds,
  };
}

function handleUnfreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
): EscrowLedger {
  assertExpectedState(ledger, 'frozen', 'unfreeze');
  assertZeroAmount(event.amountCents, 'unfreeze');
  return {
    ...ledger,
    state: 'funded',
    appliedEventIds: nextEventIds,
  };
}

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};

/**
 * Opens a new funded escrow ledger with a strictly positive bigint principal in cents.
 */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error(
      `Principal must be greater than 0n, received ${principalCents.toString()}n`,
    );
  }
  return {
    principalCents,
    heldCents: principalCents,
    releasedCents: 0n,
    refundedCents: 0n,
    state: 'funded',
    appliedEventIds: [],
  };
}

/**
 * Applies an escrow event deterministically and immutably, preserving idempotency and principal conservation.
 */
export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  if (event.eventId.length === 0) {
    throw new Error('Event ID must be a non-empty string');
  }
  if (!Object.prototype.hasOwnProperty.call(ACTION_HANDLERS, event.action)) {
    throw new Error(`Unsupported escrow action: ${String(event.action)}`);
  }

  const handler: ActionHandler = ACTION_HANDLERS[event.action];
  const nextEventIds: readonly string[] = [...ledger.appliedEventIds, event.eventId];
  return handler(ledger, event, nextEventIds);
}
