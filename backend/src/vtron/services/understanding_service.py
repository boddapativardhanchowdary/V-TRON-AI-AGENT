"""Phase 3: Deterministic Application Understanding & Module/Workflow Identification."""

from __future__ import annotations

import json
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from vtron.clock import Clock
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import (
    ApiEndpoint,
    InteractiveElement,
    Module,
    PageNode,
    TraceabilityLink,
    Workflow,
    WorkflowEdge,
)
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import AuditDecision, RiskLevel, TraceEntityType, TraceRelation
from vtron.schemas.wave1 import (
    ModuleResponse,
    UnderstandResponse,
    WorkflowResponse,
)

_HIGH_RISK_TOKENS: frozenset[str] = frozenset(
    {
        "auth",
        "login",
        "register",
        "signin",
        "signup",
        "account",
        "order",
        "checkout",
        "pay",
        "admin",
    }
)
_CRITICAL_TOKENS: frozenset[str] = frozenset({"auth", "login", "payment", "billing", "security"})
_SLUG_SAFE_RE = re.compile(r"[^A-Z0-9]+")


def _module_to_dto(row: Module) -> ModuleResponse:
    return ModuleResponse(
        id=row.id,
        project_id=row.project_id,
        knowledge_map_id=row.knowledge_map_id,
        module_code=row.module_code,
        name=row.name,
        description=row.description,
        business_purpose=row.business_purpose,
        risk_level=RiskLevel(row.risk_level),
        page_node_ids=json.loads(row.page_node_ids_json),
        inferred_validations=json.loads(row.inferred_validations_json),
        missing_validation_hints=json.loads(row.missing_validation_hints_json),
        created_at=row.created_at,
    )


def _workflow_to_dto(row: Workflow) -> WorkflowResponse:
    return WorkflowResponse(
        id=row.id,
        project_id=row.project_id,
        knowledge_map_id=row.knowledge_map_id,
        module_id=row.module_id,
        workflow_code=row.workflow_code,
        name=row.name,
        description=row.description,
        ordered_page_ids=json.loads(row.ordered_page_ids_json),
        preconditions_text=row.preconditions_text,
        business_criticality=RiskLevel(row.business_criticality),
        integration_points=json.loads(row.integration_points_json),
        created_at=row.created_at,
    )


def _derive_module_key_and_label(page: PageNode) -> tuple[str, str]:
    """Derive a domain-agnostic module key from real observed page URL template and type."""
    tpl = (page.url_template or "/").strip()
    if page.page_type in {"login", "register"}:
        return "AUTH", "Authentication & Access"
    if tpl in {"/", ""} or page.page_type == "home":
        return "HOME", "Home & Landing"
    if page.page_type == "dashboard":
        return "DASHBOARD", "Dashboard"
    if page.page_type == "settings":
        return "SETTINGS", "Settings"
    if page.page_type == "error":
        return "ERRORS", "Error Pages"

    segments = [
        seg.strip()
        for seg in tpl.split("/")
        if seg.strip() and not seg.startswith(":") and seg.lower() not in {"api", "app", "v1", "v2"}
    ]
    if not segments:
        return "GENERAL", "General Application"
    first = segments[0]
    cleaned_code = _SLUG_SAFE_RE.sub("_", first.upper()).strip("_")[:20] or "GENERAL"
    human_name = first.replace("-", " ").replace("_", " ").title()
    return cleaned_code, human_name


def _infer_risk_level(key: str, pages: Sequence[PageNode], has_forms: bool) -> RiskLevel:
    kl = key.lower()
    if any(t in kl for t in _CRITICAL_TOKENS) or any(p.requires_auth for p in pages):
        return RiskLevel.CRITICAL
    if any(t in kl for t in _HIGH_RISK_TOKENS) or has_forms:
        return RiskLevel.HIGH
    if any(p.failed_network_count > 0 or p.console_error_count > 0 for p in pages):
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


_OPTIONAL_FIELD_TOKENS: tuple[str, ...] = (
    "search",
    "filter",
    "keyword",
    "query",
    "sort",
    "notes",
    "note",
    "comment",
    "memo",
    "coupon",
    "promo",
)


def _extract_validation_analysis(
    elements: Sequence[InteractiveElement],
) -> tuple[list[str], list[str]]:
    """Inspect real interactive form/input attributes to surface present & missing validations."""
    inferred: list[str] = []
    missing: list[str] = []
    for el in elements:
        if el.element_kind not in {"input", "textarea"}:
            # Skip <select> dropdowns (bounded option list; no minlength/maxlength/pattern)
            continue
        attrs_raw = json.loads(el.validation_attrs_json) if el.validation_attrs_json else {}
        attrs = attrs_raw if isinstance(attrs_raw, dict) else {}
        label = (el.accessible_name or el.element_ref or el.tag)[:80]
        label_l = label.lower()
        inp_type = (el.input_type or "").lower()
        present: list[str] = []
        if el.is_required:
            present.append("required")
        for attr_key in ("minlength", "maxlength", "pattern", "min", "max", "step"):
            if attrs.get(attr_key) not in {None, ""}:
                present.append(f"{attr_key}={attrs[attr_key]}")
        if present:
            inferred.append(f"{label} ({', '.join(present)})")
        else:
            # Skip non-critical / optional controls (search/filter/notes/comments)
            if inp_type in {"hidden", "submit", "button", "checkbox", "radio", "search"}:
                continue
            if any(tok in label_l for tok in _OPTIONAL_FIELD_TOKENS):
                continue
            if "email" in label_l and inp_type != "email":
                missing.append(
                    f"Input '{label}' appears to be an email field but lacks type='email' "
                    "or pattern validation."
                )
            elif inp_type == "email" or "email" in label_l:
                missing.append(
                    f"Input '{label}' lacks required/pattern/maxlength validation hints."
                )
            elif (
                inp_type in {"text", "password", "number", "tel", "url", ""}
                or el.element_kind == "textarea"
            ):
                missing.append(
                    f"Input '{label}' (type={inp_type or el.element_kind}) lacks "
                    "required/minlength/maxlength/pattern validation constraints."
                )
    return inferred[:30], missing[:30]


def _extract_api_module_key(path_template: str) -> str:
    parts = [
        p.strip()
        for p in path_template.split("/")
        if p.strip() and not p.startswith(":") and p.lower() not in {"api", "v1", "v2"}
    ]
    if not parts:
        return "GENERAL"
    return _SLUG_SAFE_RE.sub("_", parts[0].upper()).strip("_")[:20] or "GENERAL"


class UnderstandingService:
    """Clusters observed Knowledge Map nodes into domain-agnostic Modules, Workflows, and Links."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        clock: Clock,
        audit: AuditLogger,
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._audit = audit

    def understand_knowledge_map(
        self,
        project_id: str,
        *,
        knowledge_map_id: str | None = None,
    ) -> UnderstandResponse:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            if repos.get_project(session, project_id) is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            kmap = (
                repos.get_knowledge_map(session, project_id, knowledge_map_id)
                if knowledge_map_id
                else repos.get_latest_knowledge_map_for_project(session, project_id)
            )
            if kmap is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "No Knowledge Map found for project. Run exploration first.",
                    "Call POST /api/projects/{project_id}/explore before /understand.",
                    http_status=404,
                    retryable=False,
                )

            pages = repos.list_all_page_nodes(session, project_id, kmap.id)
            if not pages:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Knowledge Map contains zero discovered pages.",
                    "Run exploration on a reachable URL before /understand.",
                    http_status=422,
                    retryable=False,
                )

            page_ids = [p.id for p in pages]
            page_by_id = {p.id: p for p in pages}
            elements, _elem_total = repos.list_interactive_elements_for_pages(
                session, project_id, page_ids, knowledge_map_id=kmap.id
            )
            edges, _edge_total = repos.list_workflow_edges(session, project_id, kmap.id, limit=500)
            apis, _api_total = repos.list_api_endpoints(session, project_id, kmap.id, limit=500)

            elements_by_page: dict[str, list[InteractiveElement]] = defaultdict(list)
            for el in elements:
                elements_by_page[el.page_node_id].append(el)

            apis_by_mod_key: dict[str, list[ApiEndpoint]] = defaultdict(list)
            for api in apis:
                apis_by_mod_key[_extract_api_module_key(api.path_template)].append(api)

            # Clear any previously inferred understanding for this exact knowledge_map_id
            # (only if no test cases already reference those modules to keep FKs intact!)
            existing_mods = repos.list_modules(session, project_id, knowledge_map_id=kmap.id)
            existing_by_code = {m.module_code: m for m in existing_mods}

            grouped_pages: dict[str, tuple[str, list[PageNode]]] = {}
            for page in pages:
                key, label = _derive_module_key_and_label(page)
                if key not in grouped_pages:
                    grouped_pages[key] = (label, [])
                grouped_pages[key][1].append(page)

            # Upsert Modules deterministically (preserves module IDs when re-running!)
            mod_rows_by_key: dict[str, Module] = {}
            mod_id_by_page_id: dict[str, str] = {}
            for key in sorted(grouped_pages.keys()):
                label, mod_pages = grouped_pages[key]
                mod_code = f"MOD-{key}"
                mod_elements: list[InteractiveElement] = []
                for p in mod_pages:
                    mod_elements.extend(elements_by_page.get(p.id, []))
                inferred_vals, missing_vals = _extract_validation_analysis(mod_elements)
                has_forms = any(e.element_kind in {"form", "input"} for e in mod_elements)
                risk = _infer_risk_level(key, mod_pages, has_forms)
                page_templates = sorted({p.url_template for p in mod_pages})
                desc = (
                    f"Clustered {len(mod_pages)} observed page(s) "
                    f"({', '.join(page_templates[:5])}) "
                    f"with {len(mod_elements)} interactive element(s)."
                )
                purpose = (
                    f"Supports user journeys touching {label} routes "
                    f"and {len(apis_by_mod_key.get(key, []))} discovered API endpoint(s)."
                )

                existing_mod = existing_by_code.get(mod_code)
                if existing_mod is not None:
                    existing_mod.name = label
                    existing_mod.description = desc
                    existing_mod.business_purpose = purpose
                    existing_mod.risk_level = risk.value
                    existing_mod.page_node_ids_json = json.dumps([p.id for p in mod_pages])
                    existing_mod.inferred_validations_json = json.dumps(inferred_vals)
                    existing_mod.missing_validation_hints_json = json.dumps(missing_vals)
                    mod_row = existing_mod
                else:
                    mod_row = Module(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        knowledge_map_id=kmap.id,
                        module_code=mod_code,
                        name=label,
                        description=desc,
                        business_purpose=purpose,
                        risk_level=risk.value,
                        page_node_ids_json=json.dumps([p.id for p in mod_pages]),
                        inferred_validations_json=json.dumps(inferred_vals),
                        missing_validation_hints_json=json.dumps(missing_vals),
                        created_at=now_iso,
                    )
                    session.add(mod_row)
                    session.flush()
                mod_rows_by_key[key] = mod_row
                for p in mod_pages:
                    mod_id_by_page_id[p.id] = mod_row.id

            # Rebuild workflows for this knowledge_map_id (upsert by workflow_code)
            existing_wfs = repos.list_workflows(session, project_id, knowledge_map_id=kmap.id)
            existing_wf_by_code = {w.workflow_code: w for w in existing_wfs}

            # Build real page-transition adjacency from workflow_edges
            outgoing: dict[str, list[WorkflowEdge]] = defaultdict(list)
            for edge in edges:
                if edge.from_page_id in page_by_id and edge.to_page_id in page_by_id:
                    outgoing[edge.from_page_id].append(edge)

            wf_specs: list[tuple[str, str, str, list[str], str, RiskLevel, list[str]]] = []
            seen_chains: set[tuple[str, ...]] = set()

            # 1) Multi-step journeys derived from real edges (up to 3 hops)
            for start_page in pages:
                for edge in outgoing.get(start_page.id, []):
                    chain = [start_page.id, edge.to_page_id]
                    nxt_edges = outgoing.get(edge.to_page_id, [])
                    for ne in nxt_edges:
                        if ne.to_page_id not in chain:
                            chain.append(ne.to_page_id)
                            break
                    tpl_sig = tuple(page_by_id[pid].url_template for pid in chain)
                    if tpl_sig in seen_chains or len(tpl_sig) < 2:
                        continue
                    seen_chains.add(tpl_sig)
                    mod_id = mod_id_by_page_id.get(edge.to_page_id) or mod_id_by_page_id.get(
                        start_page.id
                    )
                    wf_name = (
                        f"{page_by_id[chain[0]].url_template} -> "
                        f"{page_by_id[chain[-1]].url_template}"
                    )
                    precond = (
                        "Authenticated session required."
                        if any(page_by_id[pid].requires_auth for pid in chain)
                        else "Accessible starting from registered base URL."
                    )
                    crit = (
                        RiskLevel.CRITICAL
                        if any(page_by_id[pid].page_type in {"login", "register"} for pid in chain)
                        else (
                            RiskLevel.HIGH
                            if edge.action_type == "form_submit"
                            else RiskLevel.MEDIUM
                        )
                    )
                    integration_pts = [
                        f"API:{api.method} {api.path_template}"
                        for api in apis
                        if api.observed_from_page_id in chain
                    ][:10]
                    if mod_id is not None:
                        wf_specs.append(
                            (
                                mod_id,
                                wf_name,
                                f"Observed {edge.action_type} flow: "
                                f"{' -> '.join(tpl_sig)}.",
                                chain,
                                precond,
                                crit,
                                integration_pts,
                            )
                        )
                    if len(wf_specs) >= 20:
                        break
                if len(wf_specs) >= 20:
                    break

            # 2) Ensure every module with >=1 page has at least one workflow entry
            covered_mod_ids = {spec[0] for spec in wf_specs}
            for key in sorted(mod_rows_by_key.keys()):
                mod_row = mod_rows_by_key[key]
                if mod_row.id in covered_mod_ids:
                    continue
                mod_pages = grouped_pages[key][1]
                chain = [p.id for p in mod_pages[:3]]
                integration_pts = [
                    f"API:{api.method} {api.path_template}"
                    for api in apis_by_mod_key.get(key, [])[:10]
                ]
                wf_specs.append(
                    (
                        mod_row.id,
                        f"{mod_row.name} Core Flow",
                        f"Primary observed navigation within {mod_row.name}.",
                        chain,
                        (
                            "Authenticated session required."
                            if any(p.requires_auth for p in mod_pages)
                            else "No authentication required."
                        ),
                        RiskLevel(mod_row.risk_level),
                        integration_pts,
                    )
                )

            wf_rows: list[Workflow] = []
            for idx, (mod_id, name, desc, chain, precond, crit, int_pts) in enumerate(
                wf_specs, start=1
            ):
                wf_code = f"WF-{idx:03d}"
                existing_wf = existing_wf_by_code.get(wf_code)
                if existing_wf is not None:
                    existing_wf.module_id = mod_id
                    existing_wf.name = name
                    existing_wf.description = desc
                    existing_wf.ordered_page_ids_json = json.dumps(chain)
                    existing_wf.preconditions_text = precond
                    existing_wf.business_criticality = crit.value
                    existing_wf.integration_points_json = json.dumps(int_pts)
                    wf_row = existing_wf
                else:
                    wf_row = Workflow(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        knowledge_map_id=kmap.id,
                        module_id=mod_id,
                        workflow_code=wf_code,
                        name=name,
                        description=desc,
                        ordered_page_ids_json=json.dumps(chain),
                        preconditions_text=precond,
                        business_criticality=crit.value,
                        integration_points_json=json.dumps(int_pts),
                        created_at=now_iso,
                    )
                    session.add(wf_row)
                    session.flush()
                wf_rows.append(wf_row)

            # Create traceability_links (module -> page, module -> workflow)
            mod_ids_set = {m.id for m in mod_rows_by_key.values()}
            session.execute(
                delete(TraceabilityLink).where(
                    TraceabilityLink.project_id == project_id,
                    TraceabilityLink.source_type == TraceEntityType.MODULE.value,
                    TraceabilityLink.source_id.in_(list(mod_ids_set)),
                    TraceabilityLink.target_type.in_(
                        (TraceEntityType.PAGE.value, TraceEntityType.WORKFLOW.value)
                    ),
                )
            )
            link_count = 0
            for key in sorted(mod_rows_by_key.keys()):
                mod_row = mod_rows_by_key[key]
                for p in grouped_pages[key][1]:
                    session.add(
                        TraceabilityLink(
                            id=str(uuid.uuid4()),
                            project_id=project_id,
                            source_type=TraceEntityType.MODULE.value,
                            source_id=mod_row.id,
                            relation=TraceRelation.COVERS.value,
                            target_type=TraceEntityType.PAGE.value,
                            target_id=p.id,
                            created_at=now_iso,
                        )
                    )
                    link_count += 1
            for wf in wf_rows:
                if wf.module_id:
                    session.add(
                        TraceabilityLink(
                            id=str(uuid.uuid4()),
                            project_id=project_id,
                            source_type=TraceEntityType.MODULE.value,
                            source_id=wf.module_id,
                            relation=TraceRelation.COVERS.value,
                            target_type=TraceEntityType.WORKFLOW.value,
                            target_id=wf.id,
                            created_at=now_iso,
                        )
                    )
                    link_count += 1

            # Update knowledge map stats_json counts
            stats = json.loads(kmap.stats_json) if kmap.stats_json else {}
            stats["module_count"] = len(mod_rows_by_key)
            stats["workflow_count"] = len(wf_rows)
            kmap.stats_json = json.dumps(stats)
            session.commit()

            mod_dtos = [_module_to_dto(mod_rows_by_key[k]) for k in sorted(mod_rows_by_key.keys())]
            wf_dtos = [_workflow_to_dto(w) for w in wf_rows]

        self._audit.append(
            project_id=project_id,
            actor="agent:app_understanding",
            event_type="understanding.completed",
            target_ref=kmap.id,
            decision=AuditDecision.INFO,
            metadata={
                "modules_count": len(mod_dtos),
                "workflows_count": len(wf_dtos),
                "traceability_links_count": link_count,
            },
        )
        return UnderstandResponse(
            knowledge_map_id=kmap.id,
            modules_count=len(mod_dtos),
            workflows_count=len(wf_dtos),
            traceability_links_count=link_count,
            modules=mod_dtos,
            workflows=wf_dtos,
        )

    def list_modules(
        self, project_id: str, *, knowledge_map_id: str | None = None
    ) -> list[ModuleResponse]:
        with self._session_factory() as session:
            rows = repos.list_modules(session, project_id, knowledge_map_id=knowledge_map_id)
            return [_module_to_dto(r) for r in rows]

    def list_workflows(
        self, project_id: str, *, knowledge_map_id: str | None = None
    ) -> list[WorkflowResponse]:
        with self._session_factory() as session:
            rows = repos.list_workflows(session, project_id, knowledge_map_id=knowledge_map_id)
            return [_workflow_to_dto(r) for r in rows]
