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

function validateMonetaryAction(
  ledger: EscrowLedger,
  event: EscrowEvent,
): bigint {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot apply '${event.action}' in '${ledger.state}' state; ledger must be 'funded'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Invalid '${event.action}' amountCents ${event.amountCents}n; must be between 1n and ${ledger.heldCents}n`,
    );
  }
  return ledger.heldCents - event.amountCents;
}

function resolvePostDisbursementState(nextHeldCents: bigint): EscrowState {
  return nextHeldCents === 0n ? 'closed' : 'funded';
}

function applyStatusTransition(
  ledger: EscrowLedger,
  event: EscrowEvent,
  requiredState: EscrowState,
  targetState: EscrowState,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Action '${event.action}' requires amountCents of 0n, received ${event.amountCents}n`,
    );
  }
  if (ledger.state !== requiredState) {
    throw new Error(
      `Cannot apply '${event.action}' in '${ledger.state}' state; ledger must be '${requiredState}'`,
    );
  }
  return {
    principalCents: ledger.principalCents,
    heldCents: ledger.heldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents,
    state: targetState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleRelease(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  const nextHeldCents = validateMonetaryAction(ledger, event);
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: ledger.releasedCents + event.amountCents,
    refundedCents: ledger.refundedCents,
    state: resolvePostDisbursementState(nextHeldCents),
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleRefund(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  const nextHeldCents = validateMonetaryAction(ledger, event);
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents + event.amountCents,
    state: resolvePostDisbursementState(nextHeldCents),
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleFreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  return applyStatusTransition(ledger, event, 'funded', 'frozen');
}

function handleUnfreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  return applyStatusTransition(ledger, event, 'frozen', 'funded');
}

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error(
      `Escrow principalCents must be greater than 0n, received ${principalCents}n`,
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

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  if (!Object.hasOwn(ACTION_HANDLERS, event.action)) {
    throw new Error(`Unsupported escrow action: ${String(event.action)}`);
  }
  const handler = ACTION_HANDLERS[event.action];
  return handler(ledger, event);
}
