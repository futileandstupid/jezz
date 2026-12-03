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
) => EscrowLedger;

function assertPositivePrincipal(principalCents: bigint): void {
  if (principalCents <= 0n) {
    throw new RangeError(
      `Escrow principalCents must be greater than 0n; received ${principalCents.toString()}n.`,
    );
  }
}

function assertFundedForDisbursement(
  ledger: EscrowLedger,
  action: 'release' | 'refund',
): void {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot apply '${action}' when escrow state is '${ledger.state}'; expected 'funded'.`,
    );
  }
}

function assertDisbursementAmount(
  amountCents: bigint,
  heldCents: bigint,
  action: 'release' | 'refund',
): void {
  if (amountCents < 1n || amountCents > heldCents) {
    throw new RangeError(
      `Invalid '${action}' amount ${amountCents.toString()}n; must be between 1n and heldCents (${heldCents.toString()}n).`,
    );
  }
}

function assertZeroControlAmount(
  amountCents: bigint,
  action: 'freeze' | 'unfreeze',
): void {
  if (amountCents !== 0n) {
    throw new RangeError(
      `Action '${action}' requires amountCents === 0n; received ${amountCents.toString()}n.`,
    );
  }
}

function applyDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  action: 'release' | 'refund',
): EscrowLedger {
  assertFundedForDisbursement(ledger, action);
  assertDisbursementAmount(event.amountCents, ledger.heldCents, action);

  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';

  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents:
      action === 'release'
        ? ledger.releasedCents + event.amountCents
        : ledger.releasedCents,
    refundedCents:
      action === 'refund'
        ? ledger.refundedCents + event.amountCents
        : ledger.refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applyControlTransition(
  ledger: EscrowLedger,
  event: EscrowEvent,
  action: 'freeze' | 'unfreeze',
  expectedState: 'funded' | 'frozen',
  nextState: 'frozen' | 'funded',
): EscrowLedger {
  assertZeroControlAmount(event.amountCents, action);
  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot ${action} escrow in state '${ledger.state}'; expected '${expectedState}'.`,
    );
  }

  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleRelease(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  return applyDisbursement(ledger, event, 'release');
}

function handleRefund(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  return applyDisbursement(ledger, event, 'refund');
}

function handleFreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  return applyControlTransition(ledger, event, 'freeze', 'funded', 'frozen');
}

function handleUnfreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  return applyControlTransition(ledger, event, 'unfreeze', 'frozen', 'funded');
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
  assertPositivePrincipal(principalCents);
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
 * Applies an escrow lifecycle or disbursement event idempotently, returning a new EscrowLedger.
 */
export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }

  if (!Object.prototype.hasOwnProperty.call(ACTION_HANDLERS, event.action)) {
    throw new Error(`Unsupported escrow action: ${String(event.action)}.`);
  }

  return ACTION_HANDLERS[event.action](ledger, event);
}
