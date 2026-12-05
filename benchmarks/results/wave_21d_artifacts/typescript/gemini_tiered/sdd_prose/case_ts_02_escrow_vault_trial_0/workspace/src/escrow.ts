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
 * Opens a new funded escrow ledger with a strictly positive principal in integer cents.
 */
export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error(
      `Principal amount must be greater than 0n, received ${principalCents.toString()}n`,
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

function validateDisbursement(ledger: EscrowLedger, event: EscrowEvent): void {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${event.action} escrow in state '${ledger.state}'; escrow must be 'funded'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Disbursement amount must be between 1n and ${ledger.heldCents.toString()}n, received ${event.amountCents.toString()}n`,
    );
  }
}

function applyDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  target: 'releasedCents' | 'refundedCents',
): EscrowLedger {
  validateDisbursement(ledger, event);
  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';

  return {
    ...ledger,
    heldCents: nextHeldCents,
    releasedCents:
      target === 'releasedCents'
        ? ledger.releasedCents + event.amountCents
        : ledger.releasedCents,
    refundedCents:
      target === 'refundedCents'
        ? ledger.refundedCents + event.amountCents
        : ledger.refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleRelease(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return applyDisbursement(ledger, event, 'releasedCents');
}

function handleRefund(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return applyDisbursement(ledger, event, 'refundedCents');
}

function transitionFreezeState(
  ledger: EscrowLedger,
  event: EscrowEvent,
  requiredState: EscrowState,
  nextState: EscrowState,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Action '${event.action}' requires amountCents === 0n, received ${event.amountCents.toString()}n`,
    );
  }
  if (ledger.state !== requiredState) {
    throw new Error(
      `Cannot ${event.action} escrow in state '${ledger.state}'; expected '${requiredState}'`,
    );
  }

  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return transitionFreezeState(ledger, event, 'funded', 'frozen');
}

function handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  return transitionFreezeState(ledger, event, 'frozen', 'funded');
}

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};

/**
 * Applies an escrow event idempotently, returning a new immutable EscrowLedger.
 */
export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }

  const handler: ActionHandler | undefined = ACTION_HANDLERS[event.action];
  if (handler === undefined) {
    throw new Error(`Unsupported escrow action: ${String(event.action)}`);
  }

  return handler(ledger, event);
}
