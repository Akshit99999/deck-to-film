"""Unit tests for full-feature demo coverage."""

from __future__ import annotations

from pathlib import Path

from videogen.ingest.repo_analyzer import (
    RepoAnalysis,
    _extract_ui_hints,
    _find_routes,
    _route_files,
)
from videogen.planner import (
    DemoFlow,
    DemoStep,
    Scene,
    VideoPlan,
    uncovered_routes,
)


def _analysis(routes: list[str], ui_hints: dict[str, list[str]] | None = None) -> RepoAnalysis:
    return RepoAnalysis(
        repo_url="",
        local_path=Path("."),
        framework="next.js",
        package_manager="npm",
        language="TypeScript",
        build_command="",
        start_command="",
        port=3000,
        install_command="npm install",
        routes=routes,
        ui_hints=ui_hints or {},
    )


def _plan(flows: list[DemoFlow]) -> VideoPlan:
    return VideoPlan(
        title="Test",
        total_target_secs=240,
        accent_color="#6366f1",
        secondary_color="#818cf8",
        font_heading="Inter",
        font_body="Inter",
        voice_id="Rachel",
        scenes=[
            Scene(
                index=1,
                type="title",
                heading="Hello",
                narration="Welcome.",
            )
        ],
        demo_flows=flows,
    )


class TestNextAppRoutes:
    def test_route_groups_and_page_segments_are_cleaned(self, tmp_path: Path) -> None:
        alerts = tmp_path / "app" / "(console)" / "alerts"
        alerts.mkdir(parents=True)
        (alerts / "page.tsx").write_text("export default function Page() { return null; }")
        (tmp_path / "app" / "layout.tsx").write_text("")
        (tmp_path / "app" / "page.tsx").write_text("export default function Page() { return null; }")
        duty = tmp_path / "app" / "(console)" / "guard-duty" / "[guardId]"
        duty.mkdir(parents=True)
        (duty / "page.tsx").write_text("export default function Page() { return null; }")
        schedule = tmp_path / "app" / "(console)" / "guard-duty" / "schedule"
        schedule.mkdir(parents=True)
        (schedule / "page.tsx").write_text("export default function Page() { return null; }")

        routes = _find_routes(tmp_path, "next.js")

        assert "/alerts" in routes
        assert "/guard-duty/:guardId" in routes
        assert "/guard-duty/schedule" in routes
        assert "/" in routes
        assert not any("(console)" in r for r in routes)
        assert not any(r.endswith("/page") for r in routes)
        assert not any("layout" in r for r in routes)

    def test_pages_router_routes(self, tmp_path: Path) -> None:
        pages = tmp_path / "pages"
        pages.mkdir()
        (pages / "index.tsx").write_text("")
        (pages / "about.tsx").write_text("")
        routes = _find_routes(tmp_path, "next.js")
        assert "/" in routes
        assert "/about" in routes


class TestUiHints:
    def test_extracts_visible_labels(self, tmp_path: Path) -> None:
        app = tmp_path / "app" / "(console)" / "alerts"
        app.mkdir(parents=True)
        (app / "page.tsx").write_text(
            """
            export default function Page() {
              return (
                <section className="p-4">
                  <h1>Alert Center</h1>
                  <input placeholder="Search by plate number" />
                  <button type="button" aria-label="Export alerts">EXPORT CSV</button>
                  <button type="button" className="w-4 h-4 text-xs">DISPATCH</button>
                </section>
              );
            }
            """
        )
        hints = _extract_ui_hints(_route_files(tmp_path))
        labels = hints["/alerts"]
        assert "Alert Center" in labels
        assert "Search by plate number" in labels
        assert "EXPORT CSV" in labels
        assert "DISPATCH" in labels
        assert "w-4 h-4 text-xs" not in labels


class TestCoverage:
    def test_missing_routes_are_reported(self) -> None:
        flow = DemoFlow(
            name="alerts-flow",
            description="Alerts",
            estimated_secs=30,
            start_url="/",
            steps=[
                DemoStep(action="goto", target="/alerts", narration_cue="Open alerts."),
                DemoStep(action="click", target="text=EXPORT CSV", narration_cue="Export the list."),
            ],
        )
        analysis = _analysis(
            routes=["/", "/alerts", "/analytics", "/guard-duty/:guardId"],
        )
        assert uncovered_routes(_plan([flow]), analysis) == ["/analytics"]

    def test_click_target_counts_as_route_visit(self) -> None:
        flow = DemoFlow(
            name="nav",
            description="Nav",
            estimated_secs=30,
            start_url="/",
            steps=[DemoStep(action="click", target="a[href='/map']", narration_cue="Open the map.")],
        )
        analysis = _analysis(routes=["/", "/map"])
        assert uncovered_routes(_plan([flow]), analysis) == []

    def test_all_routes_covered(self) -> None:
        flow = DemoFlow(
            name="tour",
            description="Tour",
            estimated_secs=30,
            steps=[DemoStep(action="goto", target="/dashboard", narration_cue="Dashboard.")],
        )
        analysis = _analysis(routes=["/", "/dashboard"])
        assert uncovered_routes(_plan([flow]), analysis) == []
