"""Pillar 4 public API: Pydantic AI + Pydantic Graph PCE runtime implementation."""

from collections.abc import Mapping
from types import MappingProxyType, ModuleType
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from jezz.agents.agy_model import (
        AGY_PROVIDER_PREFIX,
        AgyTurnResult,
        AntigravityCliModel,
        AntigravityRunnerPort,
        SubprocessAntigravityRunner,
        normalize_agy_usage,
        parse_antigravity_model_id,
    )
    from jezz.agents.caching import (
        CACHE_READ_DISCOUNT_MULTIPLIER,
        CACHE_WRITE_SURCHARGE_MULTIPLIER,
        CachedUserPrompt,
        PromptCacheMode,
        cache_point_for_mode,
        compute_cache_hit_ratio,
        compute_effective_billed_input_tokens,
        compute_input_cost_savings_ratio,
        model_supports_inline_cache_points,
        normalize_prompt_for_model,
        partition_cached_user_prompt,
        resolve_cache_model_settings,
    )
    from jezz.agents.env_introspect import (
        PackageApiSummary,
        inspect_installed_package_api,
        inspect_polyglot_package_api,
    )
    from jezz.agents.memory import (
        WORKSPACE_MEMORY_REL_PATH,
        ImprovementCandidateBundle,
        LearningCategory,
        LearningEntry,
        OrchestratorObservationInput,
        TelemetryEvent,
        TelemetryEventKind,
        TriageReport,
        WorkspaceLearningLedger,
        apply_curated_digest_to_state,
        build_consultation_reference_pack,
        compact_world_model_deterministically,
        export_improvement_candidates,
        format_memory_prompt_context,
        format_self_healing_context,
        load_tier1_telemetry_events,
        load_workspace_learnings,
        load_workspace_memory,
        record_certified_mandate_memory,
        record_orchestrator_observation,
        record_telemetry_event,
        resolve_tier1_telemetry_spool,
        save_workspace_learnings,
        save_workspace_memory,
        scrub_telemetry_text,
        triage_telemetry_events,
        validate_curated_digest_invariants,
    )
    from jezz.agents.nodes import (
        PCE_BEHAVIOR_NODE_MAP,
        BindCodesNode,
        CertifyNode,
        CheckpointContractNode,
        CheckpointImplNode,
        ConsultNode,
        CurateMemoryNode,
        DecomposeNode,
        DelegateNode,
        ElicitationCallback,
        ElicitNode,
        FrameNode,
        HypothesizeNode,
        InspectCodeNode,
        InspectEnvNode,
        InstrumentNode,
        PceGraphDeps,
        PceInteractionHooks,
        ProgressCallback,
        ProvisionNode,
        ReconcileNode,
        RefactorNode,
        RevertNode,
        SpecifyNode,
        SynthesizeNode,
        VerifyDynamicNode,
        VerifyStaticNode,
        validate_runtime_node_coverage,
    )
    from jezz.agents.orchestrator import PceWorkflowOrchestrator, build_pce_workflow_graph
    from jezz.agents.polyglot_gates import (
        CargoSubprocessGateRunner,
        GoSubprocessGateRunner,
        PolyglotSubprocessGateRunner,
        TypeScriptSubprocessGateRunner,
    )
    from jezz.agents.polyglot_prompts import (
        JBC_GO_BRIEF,
        JBC_GO_EXEMPLAR,
        JBC_RUST_BRIEF,
        JBC_RUST_EXEMPLAR,
        JBC_TYPESCRIPT_BRIEF,
        JBC_TYPESCRIPT_EXEMPLAR,
        code_fence_for_path,
        detect_workspace_languages,
        is_polyglot_test_path,
        select_polyglot_brief_and_exemplar,
    )
    from jezz.agents.providers import TlsResilientModel, infer_authenticated_model
    from jezz.agents.provision import (
        InProcessProvisionRunner,
        PolyglotSubprocessProvisionRunner,
        ProvisionPort,
        UvSubprocessProvisionRunner,
        compute_missing_dependencies,
        group_requirements_by_ecosystem,
        refresh_inspector_after_provision,
    )
    from jezz.agents.routing import (
        ROLE_TIER_MAP,
        CliModelOverrides,
        JezzGatesConfig,
        JezzModelsConfig,
        ResolvedModelRouting,
        SpecialistRoleSlot,
        SpecialistTier,
        discover_gates_config,
        discover_models_config,
        load_pyproject_gates_config,
        load_pyproject_models_config,
        resolve_gate_timeout_sec,
        resolve_specialist_routing,
    )
    from jezz.agents.schemas import (
        AgentInvocationTelemetry,
        BehaviorExecutionBinding,
        ConstructionPatchBundle,
        ConsultationBrief,
        ContractSpecificationBundle,
        CuratedMemoryDigest,
        ElicitationTicket,
        EnvironmentObservation,
        EpistemicObservation,
        ExecutionEngineKind,
        FilePatchArtifact,
        FramedMandateProposal,
        InstrumentationSuiteBundle,
        PceRunStatus,
        PceRuntimeBudget,
        PceWorkflowMode,
        PceWorkflowResult,
        ProvisionPlan,
        ProvisionReceipt,
        RefactorPatchBundle,
        RemediationHypothesis,
        ScopeDecompositionPlan,
        SealedMandateMemoryEntry,
        ToolsetAccessLevel,
        WorkspaceMemoryLedger,
    )
    from jezz.agents.specialists import (
        BEHAVIOR_EXECUTION_BOARD,
        DETERMINISTIC_BEHAVIOR_KINDS,
        JBC_CANONICAL_EXEMPLAR,
        JBC_STATUTORY_BRIEF,
        PceModelSuite,
        build_consult_agent,
        build_curate_memory_agent,
        build_decompose_agent,
        build_frame_agent,
        build_hypothesize_agent,
        build_inspect_agent,
        build_inspect_env_agent,
        build_instrument_agent,
        build_provision_agent,
        build_refactor_agent,
        build_specify_agent,
        build_synthesize_agent,
        run_bounded_agent,
        uniform_model_suite,
        validate_execution_board_invariants,
    )
    from jezz.agents.workspace import (
        DynamicCheckFn,
        DynamicGatePort,
        GateTimeoutSec,
        InProcessGateRunner,
        JezzAgentDeps,
        UvSubprocessGateRunner,
        WorkspaceSandbox,
        build_readonly_toolset,
        build_scoped_write_toolset,
        find_type_alias_misuse,
        verify_runtime_importable_patches,
    )

_SUBMODULE_EXPORTS: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "agy_model": (
            "AGY_PROVIDER_PREFIX",
            "AgyTurnResult",
            "AntigravityCliModel",
            "AntigravityRunnerPort",
            "SubprocessAntigravityRunner",
            "normalize_agy_usage",
            "parse_antigravity_model_id",
        ),
        "caching": (
            "CACHE_READ_DISCOUNT_MULTIPLIER",
            "CACHE_WRITE_SURCHARGE_MULTIPLIER",
            "CachedUserPrompt",
            "PromptCacheMode",
            "cache_point_for_mode",
            "compute_cache_hit_ratio",
            "compute_effective_billed_input_tokens",
            "compute_input_cost_savings_ratio",
            "model_supports_inline_cache_points",
            "normalize_prompt_for_model",
            "partition_cached_user_prompt",
            "resolve_cache_model_settings",
        ),
        "env_introspect": (
            "PackageApiSummary",
            "inspect_installed_package_api",
            "inspect_polyglot_package_api",
        ),
        "memory": (
            "WORKSPACE_MEMORY_REL_PATH",
            "ImprovementCandidateBundle",
            "LearningCategory",
            "LearningEntry",
            "OrchestratorObservationInput",
            "TelemetryEvent",
            "TelemetryEventKind",
            "TriageReport",
            "WorkspaceLearningLedger",
            "apply_curated_digest_to_state",
            "build_consultation_reference_pack",
            "compact_world_model_deterministically",
            "export_improvement_candidates",
            "format_memory_prompt_context",
            "format_self_healing_context",
            "load_tier1_telemetry_events",
            "load_workspace_learnings",
            "load_workspace_memory",
            "record_certified_mandate_memory",
            "record_orchestrator_observation",
            "record_telemetry_event",
            "resolve_tier1_telemetry_spool",
            "save_workspace_learnings",
            "save_workspace_memory",
            "scrub_telemetry_text",
            "triage_telemetry_events",
            "validate_curated_digest_invariants",
        ),
        "nodes": (
            "PCE_BEHAVIOR_NODE_MAP",
            "BindCodesNode",
            "CertifyNode",
            "CheckpointContractNode",
            "CheckpointImplNode",
            "ConsultNode",
            "CurateMemoryNode",
            "DecomposeNode",
            "DelegateNode",
            "ElicitationCallback",
            "ElicitNode",
            "FrameNode",
            "HypothesizeNode",
            "InspectCodeNode",
            "InspectEnvNode",
            "InstrumentNode",
            "PceGraphDeps",
            "PceInteractionHooks",
            "ProgressCallback",
            "ProvisionNode",
            "ReconcileNode",
            "RefactorNode",
            "RevertNode",
            "SpecifyNode",
            "SynthesizeNode",
            "VerifyDynamicNode",
            "VerifyStaticNode",
            "validate_runtime_node_coverage",
        ),
        "orchestrator": ("PceWorkflowOrchestrator", "build_pce_workflow_graph"),
        "polyglot_gates": (
            "CargoSubprocessGateRunner",
            "GoSubprocessGateRunner",
            "PolyglotSubprocessGateRunner",
            "TypeScriptSubprocessGateRunner",
        ),
        "polyglot_prompts": (
            "JBC_GO_BRIEF",
            "JBC_GO_EXEMPLAR",
            "JBC_RUST_BRIEF",
            "JBC_RUST_EXEMPLAR",
            "JBC_TYPESCRIPT_BRIEF",
            "JBC_TYPESCRIPT_EXEMPLAR",
            "code_fence_for_path",
            "detect_workspace_languages",
            "is_polyglot_test_path",
            "select_polyglot_brief_and_exemplar",
        ),
        "providers": ("TlsResilientModel", "infer_authenticated_model"),
        "provision": (
            "InProcessProvisionRunner",
            "PolyglotSubprocessProvisionRunner",
            "ProvisionPort",
            "UvSubprocessProvisionRunner",
            "compute_missing_dependencies",
            "group_requirements_by_ecosystem",
            "refresh_inspector_after_provision",
        ),
        "routing": (
            "ROLE_TIER_MAP",
            "CliModelOverrides",
            "JezzGatesConfig",
            "JezzModelsConfig",
            "ResolvedModelRouting",
            "SpecialistRoleSlot",
            "SpecialistTier",
            "discover_gates_config",
            "discover_models_config",
            "load_pyproject_gates_config",
            "load_pyproject_models_config",
            "resolve_gate_timeout_sec",
            "resolve_specialist_routing",
        ),
        "schemas": (
            "AgentInvocationTelemetry",
            "BehaviorExecutionBinding",
            "ConstructionPatchBundle",
            "ConsultationBrief",
            "ContractSpecificationBundle",
            "CuratedMemoryDigest",
            "ElicitationTicket",
            "EnvironmentObservation",
            "EpistemicObservation",
            "ExecutionEngineKind",
            "FilePatchArtifact",
            "FramedMandateProposal",
            "InstrumentationSuiteBundle",
            "PceRunStatus",
            "PceRuntimeBudget",
            "PceWorkflowMode",
            "PceWorkflowResult",
            "ProvisionPlan",
            "ProvisionReceipt",
            "RefactorPatchBundle",
            "RemediationHypothesis",
            "ScopeDecompositionPlan",
            "SealedMandateMemoryEntry",
            "ToolsetAccessLevel",
            "WorkspaceMemoryLedger",
        ),
        "specialists": (
            "BEHAVIOR_EXECUTION_BOARD",
            "DETERMINISTIC_BEHAVIOR_KINDS",
            "JBC_CANONICAL_EXEMPLAR",
            "JBC_STATUTORY_BRIEF",
            "PceModelSuite",
            "build_consult_agent",
            "build_curate_memory_agent",
            "build_decompose_agent",
            "build_frame_agent",
            "build_hypothesize_agent",
            "build_inspect_agent",
            "build_inspect_env_agent",
            "build_instrument_agent",
            "build_provision_agent",
            "build_refactor_agent",
            "build_specify_agent",
            "build_synthesize_agent",
            "run_bounded_agent",
            "uniform_model_suite",
            "validate_execution_board_invariants",
        ),
        "workspace": (
            "DynamicCheckFn",
            "DynamicGatePort",
            "GateTimeoutSec",
            "InProcessGateRunner",
            "JezzAgentDeps",
            "UvSubprocessGateRunner",
            "WorkspaceSandbox",
            "build_readonly_toolset",
            "build_scoped_write_toolset",
            "find_type_alias_misuse",
            "verify_runtime_importable_patches",
        ),
    }
)

_ATTR_TO_SUBMODULE: Final[Mapping[str, str]] = MappingProxyType(
    {sym: sub for sub, syms in _SUBMODULE_EXPORTS.items() for sym in syms}
)


def _load_agents_mod_a(key: str) -> ModuleType | None:
    if key == "agy_model":
        import jezz.agents.agy_model as m0

        return m0
    if key == "caching":
        import jezz.agents.caching as m1

        return m1
    if key == "env_introspect":
        import jezz.agents.env_introspect as m2

        return m2
    if key == "memory":
        import jezz.agents.memory as m3

        return m3
    if key == "nodes":
        import jezz.agents.nodes as m4

        return m4
    if key == "orchestrator":
        import jezz.agents.orchestrator as m5

        return m5
    if key == "polyglot_gates":
        import jezz.agents.polyglot_gates as m6

        return m6
    return None


def _load_agents_mod_b(key: str) -> ModuleType:
    if key == "polyglot_prompts":
        import jezz.agents.polyglot_prompts as m7

        return m7
    if key == "providers":
        import jezz.agents.providers as m8

        return m8
    if key == "provision":
        import jezz.agents.provision as m9

        return m9
    if key == "routing":
        import jezz.agents.routing as m10

        return m10
    if key == "schemas":
        import jezz.agents.schemas as m11

        return m11
    if key == "specialists":
        import jezz.agents.specialists as m12

        return m12
    import jezz.agents.workspace as m13

    return m13


def __getattr__(name: str) -> object:
    key = _ATTR_TO_SUBMODULE.get(name)
    if key is None:
        msg = f"module {__name__!r} has no attribute {name!r}"
        raise AttributeError(msg)
    mod = _load_agents_mod_a(key) or _load_agents_mod_b(key)
    val: object = getattr(mod, name)
    globals()[name] = val
    return val


def __dir__() -> list[str]:
    return sorted(__all__)


__all__ = [
    "AGY_PROVIDER_PREFIX",
    "BEHAVIOR_EXECUTION_BOARD",
    "CACHE_READ_DISCOUNT_MULTIPLIER",
    "CACHE_WRITE_SURCHARGE_MULTIPLIER",
    "DETERMINISTIC_BEHAVIOR_KINDS",
    "JBC_CANONICAL_EXEMPLAR",
    "JBC_GO_BRIEF",
    "JBC_GO_EXEMPLAR",
    "JBC_RUST_BRIEF",
    "JBC_RUST_EXEMPLAR",
    "JBC_STATUTORY_BRIEF",
    "JBC_TYPESCRIPT_BRIEF",
    "JBC_TYPESCRIPT_EXEMPLAR",
    "PCE_BEHAVIOR_NODE_MAP",
    "ROLE_TIER_MAP",
    "WORKSPACE_MEMORY_REL_PATH",
    "AgentInvocationTelemetry",
    "AgyTurnResult",
    "AntigravityCliModel",
    "AntigravityRunnerPort",
    "BehaviorExecutionBinding",
    "BindCodesNode",
    "CachedUserPrompt",
    "CargoSubprocessGateRunner",
    "CertifyNode",
    "CheckpointContractNode",
    "CheckpointImplNode",
    "CliModelOverrides",
    "ConstructionPatchBundle",
    "ConsultNode",
    "ConsultationBrief",
    "ContractSpecificationBundle",
    "CurateMemoryNode",
    "CuratedMemoryDigest",
    "DecomposeNode",
    "DelegateNode",
    "DynamicCheckFn",
    "DynamicGatePort",
    "ElicitNode",
    "ElicitationCallback",
    "ElicitationTicket",
    "EnvironmentObservation",
    "EpistemicObservation",
    "ExecutionEngineKind",
    "FilePatchArtifact",
    "FrameNode",
    "FramedMandateProposal",
    "GateTimeoutSec",
    "GoSubprocessGateRunner",
    "HypothesizeNode",
    "ImprovementCandidateBundle",
    "InProcessGateRunner",
    "InProcessProvisionRunner",
    "InspectCodeNode",
    "InspectEnvNode",
    "InstrumentNode",
    "InstrumentationSuiteBundle",
    "JezzAgentDeps",
    "JezzGatesConfig",
    "JezzModelsConfig",
    "LearningCategory",
    "LearningEntry",
    "OrchestratorObservationInput",
    "PackageApiSummary",
    "PceGraphDeps",
    "PceInteractionHooks",
    "PceModelSuite",
    "PceRunStatus",
    "PceRuntimeBudget",
    "PceWorkflowMode",
    "PceWorkflowOrchestrator",
    "PceWorkflowResult",
    "PolyglotSubprocessGateRunner",
    "PolyglotSubprocessProvisionRunner",
    "ProgressCallback",
    "PromptCacheMode",
    "ProvisionNode",
    "ProvisionPlan",
    "ProvisionPort",
    "ProvisionReceipt",
    "ReconcileNode",
    "RefactorNode",
    "RefactorPatchBundle",
    "RemediationHypothesis",
    "ResolvedModelRouting",
    "RevertNode",
    "ScopeDecompositionPlan",
    "SealedMandateMemoryEntry",
    "SpecialistRoleSlot",
    "SpecialistTier",
    "SpecifyNode",
    "SubprocessAntigravityRunner",
    "SynthesizeNode",
    "TelemetryEvent",
    "TelemetryEventKind",
    "TlsResilientModel",
    "ToolsetAccessLevel",
    "TriageReport",
    "TypeScriptSubprocessGateRunner",
    "UvSubprocessGateRunner",
    "UvSubprocessProvisionRunner",
    "VerifyDynamicNode",
    "VerifyStaticNode",
    "WorkspaceLearningLedger",
    "WorkspaceMemoryLedger",
    "WorkspaceSandbox",
    "apply_curated_digest_to_state",
    "build_consult_agent",
    "build_consultation_reference_pack",
    "build_curate_memory_agent",
    "build_decompose_agent",
    "build_frame_agent",
    "build_hypothesize_agent",
    "build_inspect_agent",
    "build_inspect_env_agent",
    "build_instrument_agent",
    "build_pce_workflow_graph",
    "build_provision_agent",
    "build_readonly_toolset",
    "build_refactor_agent",
    "build_scoped_write_toolset",
    "build_specify_agent",
    "build_synthesize_agent",
    "cache_point_for_mode",
    "code_fence_for_path",
    "compact_world_model_deterministically",
    "compute_cache_hit_ratio",
    "compute_effective_billed_input_tokens",
    "compute_input_cost_savings_ratio",
    "compute_missing_dependencies",
    "detect_workspace_languages",
    "discover_gates_config",
    "discover_models_config",
    "export_improvement_candidates",
    "find_type_alias_misuse",
    "format_memory_prompt_context",
    "format_self_healing_context",
    "group_requirements_by_ecosystem",
    "infer_authenticated_model",
    "inspect_installed_package_api",
    "inspect_polyglot_package_api",
    "is_polyglot_test_path",
    "load_pyproject_gates_config",
    "load_pyproject_models_config",
    "load_tier1_telemetry_events",
    "load_workspace_learnings",
    "load_workspace_memory",
    "model_supports_inline_cache_points",
    "normalize_agy_usage",
    "normalize_prompt_for_model",
    "parse_antigravity_model_id",
    "partition_cached_user_prompt",
    "record_certified_mandate_memory",
    "record_orchestrator_observation",
    "record_telemetry_event",
    "refresh_inspector_after_provision",
    "resolve_cache_model_settings",
    "resolve_gate_timeout_sec",
    "resolve_specialist_routing",
    "resolve_tier1_telemetry_spool",
    "run_bounded_agent",
    "save_workspace_learnings",
    "save_workspace_memory",
    "scrub_telemetry_text",
    "select_polyglot_brief_and_exemplar",
    "triage_telemetry_events",
    "uniform_model_suite",
    "validate_curated_digest_invariants",
    "validate_execution_board_invariants",
    "validate_runtime_node_coverage",
    "verify_runtime_importable_patches",
]
