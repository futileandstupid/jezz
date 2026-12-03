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

function applyFreezeTransition(
  ledger: EscrowLedger,
  event: EscrowEvent,
  expectedState: EscrowState,
  nextState: EscrowState,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(`${event.action} event requires amountCents === 0n`);
  }
  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot ${event.action} escrow from state '${ledger.state}'; expected '${expectedState}'`,
    );
  }
  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

function applySettlement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  kind: 'release' | 'refund',
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${kind} funds in state '${ledger.state}'; expected 'funded'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `${kind} amountCents (${event.amountCents}) must be between 1n and heldCents (${ledger.heldCents})`,
    );
  }
  const nextHeld: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded';
  return {
    ...ledger,
    heldCents: nextHeld,
    releasedCents:
      kind === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents,
    refundedCents:
      kind === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  freeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyFreezeTransition(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyFreezeTransition(ledger, event, 'frozen', 'funded'),
  release: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applySettlement(ledger, event, 'release'),
  refund: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applySettlement(ledger, event, 'refund'),
};

export function openEscrow(principalCents: bigint): EscrowLedger {
  if (principalCents <= 0n) {
    throw new Error('principalCents must be strictly positive (> 0n)');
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

export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger {
  if (ledger.appliedEventIds.includes(event.eventId)) {
    return ledger;
  }
  if (!Object.prototype.hasOwnProperty.call(ACTION_HANDLERS, event.action)) {
    throw new Error(`Unsupported escrow action: ${String(event.action)}`);
  }
  const handler: ActionHandler = ACTION_HANDLERS[event.action];
  return handler(ledger, event);
}
