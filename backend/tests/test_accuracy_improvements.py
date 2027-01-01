"""Accuracy regression tests: title, page_type, module clustering, locators & FP prevention."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from vtron.agents.test_case_generation import (
    GroundedElementInput,
    GroundedPageInput,
    generate_grounded_cases_for_module,
)
from vtron.agents.test_execution import _looks_like_css_selector, classify_failure
from vtron.browser.dom_a11y_extractor import extract_dom_a11y_from_html
from vtron.config import load_settings
from vtron.schemas.enums import FailureClass, PageType
from vtron.services.understanding_service import _extract_validation_analysis

_EVALS_DIR = Path(__file__).resolve().parents[2] / "evals" / "fixtures"
if str(_EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(_EVALS_DIR))


def test_page_type_classification_does_not_collapse_to_home() -> None:
    html_basic = "<html><head><title>App</title></head><body><h1>Page</h1></body></html>"
    html_list = (
        "<html><head><title>Catalog</title></head><body>"
        "<h1>Catalog</h1><table><tr><th>Item</th></tr></table></body></html>"
    )
    html_form = (
        "<html><head><title>New Order</title></head><body>"
        "<h1>New Order</h1><form><input name='item'/><input name='qty'/></form></body></html>"
    )
    assert extract_dom_a11y_from_html(
        html_basic, url="http://127.0.0.1:8081/"
    ).page_type == PageType.HOME
    assert extract_dom_a11y_from_html(
        html_basic, url="http://127.0.0.1:8081/home"
    ).page_type == PageType.HOME
    assert extract_dom_a11y_from_html(
        html_list, url="http://127.0.0.1:8081/catalog"
    ).page_type == PageType.LIST
    assert extract_dom_a11y_from_html(
        html_form, url="http://127.0.0.1:8081/orders/new"
    ).page_type == PageType.FORM
    assert extract_dom_a11y_from_html(
        html_basic, url="http://127.0.0.1:8081/about"
    ).page_type == PageType.OTHER
    assert extract_dom_a11y_from_html(
        html_basic, url="http://127.0.0.1:8081/items/1"
    ).page_type == PageType.DETAIL
    assert extract_dom_a11y_from_html(
        html_basic, url="http://127.0.0.1:8081/login"
    ).page_type == PageType.LOGIN


def test_headings_and_css_locators_extracted_accurately() -> None:
    html = """
    <html>
      <head><title>Fixture Shop — Home</title></head>
      <body>
        <h1>Welcome to Fixture Shop</h1>
        <form>
          <input id="kw" name="q" type="text" placeholder="Filter by keyword" />
          <input name="customer_email" type="email" required placeholder="you@example.com" />
        </form>
      </body>
    </html>
    """
    snap = extract_dom_a11y_from_html(html, url="http://127.0.0.1:8081/catalog")
    assert snap.title == "Fixture Shop — Home"
    assert snap.headings == ["Welcome to Fixture Shop"]
    kw = next(e for e in snap.elements if e.accessible_name == "Filter by keyword")
    assert kw.locator_candidates[0] == {"strategy": "css", "value": "#kw"}
    assert kw.locator_candidates[1] == {"strategy": "css", "value": "input[name='q']"}


def test_validation_analysis_skips_select_and_search_noise() -> None:
    from vtron.db.models import InteractiveElement

    elems = [
        InteractiveElement(
            id="1",
            project_id="p",
            page_node_id="n",
            element_ref="e1",
            tag="input",
            role="textbox",
            accessible_name="Filter by keyword",
            element_kind="input",
            locator_candidates_json="[]",
            input_type="text",
            is_required=0,
            validation_attrs_json="{}",
            safety_flag="safe",
            created_at="2027-01-01T00:00:00.000Z",
        ),
        InteractiveElement(
            id="2",
            project_id="p",
            page_node_id="n",
            element_ref="e2",
            tag="select",
            role="combobox",
            accessible_name="category",
            element_kind="select",
            locator_candidates_json="[]",
            input_type=None,
            is_required=0,
            validation_attrs_json="{}",
            safety_flag="safe",
            created_at="2027-01-01T00:00:00.000Z",
        ),
        InteractiveElement(
            id="3",
            project_id="p",
            page_node_id="n",
            element_ref="e3",
            tag="input",
            role="textbox",
            accessible_name="customer_email",
            element_kind="input",
            locator_candidates_json="[]",
            input_type="text",
            is_required=0,
            validation_attrs_json="{}",
            safety_flag="safe",
            created_at="2027-01-01T00:00:00.000Z",
        ),
    ]
    _inferred, missing = _extract_validation_analysis(elems)
    assert len(missing) == 1
    assert "customer_email" in missing[0]
    assert "type='email'" in missing[0]


def test_test_case_gen_never_asserts_synthetic_module_name_or_bad_search_selector() -> None:
    page = GroundedPageInput(
        id="p1",
        url_raw="http://127.0.0.1:8081/",
        url_template="/",
        page_type="home",
        title=None,
        requires_auth=False,
        visible_heading=None,
    )
    search_inp = GroundedElementInput(
        id="el1",
        page_node_id="p1",
        element_ref="e1",
        tag="input",
        element_kind="input",
        accessible_name="Filter by keyword",
        input_type="text",
        is_required=False,
        safety_flag="safe",
        locator_candidates=[{"strategy": "css", "value": "input[name='q']"}],
    )
    email_inp = GroundedElementInput(
        id="el2",
        page_node_id="p1",
        element_ref="e2",
        tag="input",
        element_kind="input",
        accessible_name="Customer Email",
        input_type="email",
        is_required=True,
        safety_flag="safe",
        locator_candidates=[{"strategy": "css", "value": "input[name='email']"}],
    )

    cases_no_title = generate_grounded_cases_for_module(
        module_id="m1",
        module_code="MOD-HOME",
        module_name="Home & Landing",
        workflow_id=None,
        pages=[page],
        elements=[search_inp],
        apis=[],
        is_prod_read_only=False,
    )
    # Must NEVER assert synthetic "Home & Landing"
    all_serialized = json.dumps([s.model_dump() for c in cases_no_title for s in c.steps])
    assert "Home & Landing" not in all_serialized
    assert "input_validation" not in all_serialized

    cases_with_email = generate_grounded_cases_for_module(
        module_id="m2",
        module_code="MOD-ORDERS",
        module_name="Orders",
        workflow_id=None,
        pages=[
            GroundedPageInput(
                id="p2",
                url_raw="http://127.0.0.1:8081/orders/new",
                url_template="/orders/new",
                page_type="form",
                title="Orders — New",
                requires_auth=False,
                visible_heading="Create Order",
            )
        ],
        elements=[email_inp],
        apis=[],
        is_prod_read_only=False,
    )
    primary = cases_with_email[0]
    assert primary.steps[1].assertion_spec is not None
    assert primary.steps[1].assertion_spec.expected == "Create Order"
    neg = next(c for c in cases_with_email if "negative validation" in c.scenario_title)
    assert neg.steps[1].assertion_spec is not None
    assert neg.steps[1].assertion_spec.selector == "input[name='email']"
    bnd = next(c for c in cases_with_email if "boundary value" in c.scenario_title)
    assert bnd.steps[1].target_hint == "input[name='email']"


def test_locator_helpers_and_failure_classification() -> None:
    assert _looks_like_css_selector("#kw") is True
    assert _looks_like_css_selector("input[name='q']") is True
    assert _looks_like_css_selector("[data-testid='email']") is True
    assert _looks_like_css_selector("Filter by keyword") is False

    assert (
        classify_failure(TimeoutError("Timeout 10000ms exceeded. waiting for locator('#missing')"))
        == FailureClass.INCONCLUSIVE
    )
    assert (
        classify_failure(RuntimeError("net::ERR_CONNECTION_REFUSED"))
        == FailureClass.NETWORK_FAILURE
    )
    assert classify_failure(AssertionError("expected 22.0 got 21.0")) == FailureClass.ACTUAL_DEFECT


@pytest.mark.asyncio
async def test_live_chrome_accuracy_zero_false_positives_on_fixture_shop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full live headless Chrome pipeline verifying title, modules, and 0 FP confirmed bugs."""
    from fastapi.testclient import TestClient
    from synthetic_app import run_fixture_server

    from vtron.api.main import create_app

    data_dir = tmp_path / "data"
    empty_env = tmp_path / "empty.env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.setenv("VTRON_EPHEMERAL_DEV_KEY", "1")
    monkeypatch.setenv("VTRON_DATA_DIR", str(data_dir))
    monkeypatch.setenv("VTRON_LLM_MODE", "mock_replay")
    monkeypatch.setenv("VTRON_PORT", "18891")
    monkeypatch.delenv("VTRON_MASTER_KEY", raising=False)
    monkeypatch.delenv("VTRON_ADMIN_TOKEN", raising=False)

    settings = load_settings(env_file=empty_env, scrub_env=False)
    app = create_app(settings=settings, run_migrations=True)
    token = settings.admin_token.get_secret_value()

    with (
        TestClient(app, base_url="http://127.0.0.1:18891") as client,
        run_fixture_server(vtron_port=18891, version="v1") as fixture_url,
    ):
        auth = client.post(
            "/api/auth/session",
            json={"admin_token": token},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert auth.status_code == 200
        hdrs = {
            "Origin": "http://127.0.0.1:5173",
            "X-Vtron-CSRF": auth.json()["csrf_token"],
        }

        reg = client.post(
            "/api/projects",
            headers=hdrs,
            json={
                "name": "Accuracy Shop",
                "env_type": "local",
                "base_url": fixture_url,
                "auto_probe": False,
            },
        )
        assert reg.status_code == 201
        pid = reg.json()["id"]

        p1 = client.post(
            f"/api/projects/{pid}/pipeline",
            headers=hdrs,
            json={"mode": "full_until_approval", "max_pages": 10, "max_depth": 2},
        )
        assert p1.status_code == 200, p1.text
        kmap_id = p1.json()["knowledge_map_id"]

        kmap = client.get(f"/api/projects/{pid}/knowledge-maps/{kmap_id}", headers=hdrs).json()
        pages = kmap.get("page_nodes") or kmap["pages"]
        assert len(pages) >= 5
        # BEFORE fix: 0/6 titles extracted! AFTER fix: 100% real titles!
        titles_present = sum(1 for p in pages if p["title"])
        assert titles_present == len(pages), [
            (p["url_template"], p["title"]) for p in pages
        ]

        # BEFORE fix: /catalog, /orders/new, /about all labeled 'home'!
        by_tpl = {p["url_template"]: p["page_type"] for p in pages}
        assert by_tpl["/"] == "home"
        if "/catalog" in by_tpl:
            assert by_tpl["/catalog"] == "list"
        if "/orders/new" in by_tpl:
            assert by_tpl["/orders/new"] == "form"
        if "/about" in by_tpl:
            assert by_tpl["/about"] == "other"

        # BEFORE fix: only 3 modules (all lumped into MOD-HOME)!
        mods = client.get(f"/api/projects/{pid}/modules", headers=hdrs).json()
        mod_codes = {m["module_code"] for m in mods}
        assert {"MOD-HOME", "MOD-CATALOG", "MOD-ORDERS", "MOD-ABOUT"} <= mod_codes, mod_codes

        # Approve all generated cases & execute + detect bugs in live Chrome!
        cases = client.get(f"/api/projects/{pid}/test-cases", headers=hdrs).json()
        assert len(cases) >= 8
        ap = client.post(
            f"/api/projects/{pid}/test-cases/approve",
            headers=hdrs,
            json={
                "test_case_ids": [c["id"] for c in cases],
                "decision": "approved",
                "reviewer": "operator",
            },
        )
        assert ap.status_code == 200

        p2 = client.post(
            f"/api/projects/{pid}/pipeline",
            headers=hdrs,
            json={"mode": "post_approval", "include_pdf": False, "include_xlsx": False},
        )
        assert p2.status_code == 200, p2.text

        bugs = client.get(f"/api/projects/{pid}/bugs", headers=hdrs).json()
        confirmed_bugs = [b for b in bugs if b["bug_status"] == "confirmed"]
        # BEFORE fix: 2/2 FALSE-POSITIVE confirmed High bugs!
        # AFTER fix: 0 false-positive confirmed bugs on clean public routes!
        missing_hints = [h for m in mods for h in m["missing_validation_hints"]]
        print(
            "\nACCURACY_METRICS:",
            json.dumps(
                {
                    "pages": len(pages),
                    "titles_extracted": titles_present,
                    "page_types": by_tpl,
                    "modules": sorted(mod_codes),
                    "missing_validation_hints_count": len(missing_hints),
                    "missing_validation_hints": missing_hints,
                    "total_cases": len(cases),
                    "passed_cases": sum(
                        1
                        for c in client.get(f"/api/projects/{pid}/test-cases", headers=hdrs).json()
                        if c["execution_status"] == "PASS"
                    ),
                    "failed_cases": sum(
                        1
                        for c in client.get(f"/api/projects/{pid}/test-cases", headers=hdrs).json()
                        if c["execution_status"] == "FAIL"
                    ),
                    "total_bugs": len(bugs),
                    "confirmed_bugs": len(confirmed_bugs),
                },
                indent=2,
            ),
        )
        assert len(confirmed_bugs) == 0, confirmed_bugs
