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

type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;

/**
 * Opens a new escrow ledger with a strictly positive principal in cents.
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

function transitionHoldState(
  ledger: EscrowLedger,
  event: EscrowEvent,
  expectedState: EscrowState,
  targetState: EscrowState,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Action '${event.action}' requires amountCents === 0n, received ${event.amountCents.toString()}n`,
    );
  }
  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot apply '${event.action}' when ledger state is '${ledger.state}' (expected '${expectedState}')`,
    );
  }
  return {
    ...ledger,
    state: targetState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return transitionHoldState(ledger, event, 'funded', 'frozen');
}

function handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return transitionHoldState(ledger, event, 'frozen', 'funded');
}

function validateDisbursement(ledger: EscrowLedger, event: EscrowEvent): bigint {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot apply '${event.action}' when ledger state is '${ledger.state}' (expected 'funded')`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Disbursement amountCents (${event.amountCents.toString()}n) must be between 1n and heldCents (${ledger.heldCents.toString()}n)`,
    );
  }
  return ledger.heldCents - event.amountCents;
}

function handleRelease(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  const nextHeldCents: bigint = validateDisbursement(ledger, event);
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: ledger.releasedCents + event.amountCents,
    refundedCents: ledger.refundedCents,
    state: nextHeldCents === 0n ? 'closed' : 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleRefund(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  const nextHeldCents: bigint = validateDisbursement(ledger, event);
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents + event.amountCents,
    state: nextHeldCents === 0n ? 'closed' : 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

const ACTION_HANDLERS: Record<ActionKind, ActionHandler> = {
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
  release: handleRelease,
  refund: handleRefund,
};

/**
 * Applies an escrow event idempotently, returning a new EscrowLedger.
 */
export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  const handler: ActionHandler = ACTION_HANDLERS[event.action];
  return handler(ledger, event);
}
