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

function assertDisbursementAllowed(
  ledger: EscrowLedger,
  event: EscrowEvent,
): void {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${event.action} funds when escrow is in state '${ledger.state}'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Invalid ${event.action} amount ${event.amountCents.toString()}: must be between 1 and ${ledger.heldCents.toString()}`,
    );
  }
}

function handleRelease(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  assertDisbursementAllowed(ledger, event);
  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextReleasedCents: bigint = ledger.releasedCents + event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: nextReleasedCents,
    refundedCents: ledger.refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleRefund(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  assertDisbursementAllowed(ledger, event);
  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextRefundedCents: bigint = ledger.refundedCents + event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';
  return {
    principalCents: ledger.principalCents,
    heldCents: nextHeldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: nextRefundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleFreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Freeze amount must be 0n, received ${event.amountCents.toString()}`,
    );
  }
  if (ledger.state !== 'funded') {
    throw new Error(`Cannot freeze escrow in state '${ledger.state}'`);
  }
  return {
    principalCents: ledger.principalCents,
    heldCents: ledger.heldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents,
    state: 'frozen',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function handleUnfreeze(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Unfreeze amount must be 0n, received ${event.amountCents.toString()}`,
    );
  }
  if (ledger.state !== 'frozen') {
    throw new Error(`Cannot unfreeze escrow in state '${ledger.state}'`);
  }
  return {
    principalCents: ledger.principalCents,
    heldCents: ledger.heldCents,
    releasedCents: ledger.releasedCents,
    refundedCents: ledger.refundedCents,
    state: 'funded',
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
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
      `principalCents must be greater than 0n, received ${principalCents.toString()}`,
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
  if (event.eventId.trim().length === 0) {
    throw new Error('eventId must be a non-empty string');
  }
  if (!Object.hasOwn(ACTION_HANDLERS, event.action)) {
    throw new Error(`Unknown escrow action: ${String(event.action)}`);
  }
  return ACTION_HANDLERS[event.action](ledger, event);
}
