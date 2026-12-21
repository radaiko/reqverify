"""`playwright` backend + driver behind the optional `[browser]` extra."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import yaml_lite
from ..backends.base import Backend
from .base import Driver, DriverResult, DriverUnavailable
from .screenshots import compare_to_baseline

INSTALL_HINT = (
    "playwright is not installed; install the optional extra with "
    "`pip install 'reqverify[browser]'` and run `playwright install chromium`"
)


def _import_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # optional dependency
        raise DriverUnavailable(INSTALL_HINT) from exc
    return sync_playwright


class PlaywrightBackend(Backend):
    name = "playwright"

    def __init__(self, page: Any):
        self.page = page
        self.last_screenshot: str | None = None

    def capabilities(self) -> dict[str, Any]:
        return {"screenshot": True, "tree": True, "actions": ["goto", "click", "fill", "screenshot"]}

    def observe(self) -> dict[str, Any]:
        try:
            text = self.page.inner_text("body")
        except Exception:
            text = ""
        return {
            "screenshot": self.last_screenshot,
            "tree": {"url": getattr(self.page, "url", ""), "visible_text": text},
        }

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        kind = action.get("type")
        if kind == "goto":
            self.page.goto(str(action["url"]))
        elif kind == "click":
            self.page.click(str(action["selector"]))
        elif kind == "fill":
            self.page.fill(str(action["selector"]), str(action.get("value", "")))
        elif kind == "screenshot":
            path = Path(str(action["path"]))
            path.parent.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(path))
            self.last_screenshot = str(path)
            return {"screenshot": str(path)}
        else:
            raise ValueError(f"playwright backend does not support action {kind!r}")
        return {"ok": True}


class PlaywrightDriver(Driver):
    name = "playwright"

    def execute(
        self,
        flow_path: str,
        *,
        root: Path,
        platform: str,
        config: dict[str, Any],
        variables: dict[str, str],
        run_dir: Path,
        workdir: Path,
    ) -> DriverResult:
        sync_playwright = _import_playwright()
        path = Path(flow_path)
        if not path.is_absolute():
            path = root / path
        if not path.exists():
            raise FileNotFoundError(f"Playwright journey not found: {path}")
        flow = yaml_lite.parse(path.read_text(encoding="utf-8"))
        if not isinstance(flow, dict):
            raise ValueError(f"Playwright journey must be a mapping: {path}")
        options = dict(config.get("options") or {})
        run_dir.mkdir(parents=True, exist_ok=True)
        artifacts: list[dict[str, str]] = []
        assertions: list[dict[str, Any]] = []
        result = "passed"

        from ..journey import interpolate

        flow = interpolate(flow, variables)
        url = flow.get("url")
        if not url and flow.get("path"):
            target = Path(str(flow["path"]))
            if not target.is_absolute():
                target = root / target
            url = target.resolve().as_uri() if target.exists() else f"file://{target}"
        if not url:
            raise ValueError("Playwright journey needs `url` or `path`")

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(headless=not options.get("headed", False))
            except Exception as exc:
                detail = (
                    "Playwright could not launch Chromium; run `playwright install chromium` "
                    "and install OS dependencies (e.g. `playwright install-deps chromium`): " + str(exc)[:600]
                )
                return DriverResult(
                    result="error",
                    assertions=[{"name": "browser_launch", "result": "error", "detail": detail}],
                    artifacts=[],
                    error=detail,
                )
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            backend = PlaywrightBackend(page)
            try:
                backend.act({"type": "goto", "url": url})
                before = run_dir / "screenshot_before.png"
                backend.act({"type": "screenshot", "path": str(before)})
                artifacts.append({"kind": "screenshot_before", "path": "screenshot_before.png"})
                for idx, step in enumerate(flow.get("steps", []) or []):
                    if not isinstance(step, dict) or not step:
                        assertions.append({"name": f"step {idx}", "result": "error", "detail": "unsupported step"})
                        result = "error"
                        continue
                    if "goto" in step:
                        backend.act({"type": "goto", "url": str(step["goto"])})
                    elif "click" in step:
                        backend.act({"type": "click", "selector": str(step["click"])})
                    elif "fill" in step:
                        spec = step["fill"]
                        backend.act(
                            {"type": "fill", "selector": str(spec.get("selector")), "value": spec.get("value", "")}
                        )
                    elif "assert_visible" in step:
                        wanted = str(step["assert_visible"])
                        obs = backend.observe()
                        ok = wanted in (obs["tree"].get("visible_text") or "")
                        assertions.append(
                            {
                                "name": "assert_visible",
                                "result": "passed" if ok else "failed",
                                "detail": f"{wanted!r} " + ("visible" if ok else "not visible"),
                            }
                        )
                        if not ok:
                            result = "failed"
                    elif "assert_text" in step:
                        wanted = str(step["assert_text"])
                        body = page.content()
                        ok = wanted in body
                        assertions.append(
                            {
                                "name": "assert_text",
                                "result": "passed" if ok else "failed",
                                "detail": f"{wanted!r} " + ("present" if ok else "absent"),
                            }
                        )
                        if not ok:
                            result = "failed"
                    else:
                        assertions.append(
                            {"name": f"step {idx}", "result": "error", "detail": f"unsupported step {step!r}"}
                        )
                        result = "error"
                after = run_dir / "screenshot_after.png"
                backend.act({"type": "screenshot", "path": str(after)})
                artifacts.append({"kind": "screenshot_after", "path": "screenshot_after.png"})
                if options.get("compare_baseline"):
                    assertion, diff_artifact = compare_to_baseline(root, platform, path.stem, after, run_dir)
                    assertions.append(assertion)
                    if diff_artifact:
                        artifacts.append(diff_artifact)
                    if assertion["result"] != "passed":
                        result = "failed"
            except Exception as exc:
                assertions.append({"name": "playwright_execution", "result": "error", "detail": str(exc)})
                result = "error"
            finally:
                browser.close()
        if not assertions:
            assertions = [{"name": "journey_completed", "result": "passed", "detail": "no assertions"}]
        return DriverResult(result=result, assertions=assertions, artifacts=artifacts)
