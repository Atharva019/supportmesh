"""The browser workspace is served by the normal API application."""

from fastapi.testclient import TestClient

from supportmesh.api.main import create_app


def test_workspace_serves_its_shell_and_assets() -> None:
    client = TestClient(create_app())

    home = client.get("/", follow_redirects=False)
    assert home.status_code == 307
    assert home.headers["location"] == "/workspace/"

    shell = client.get(home.headers["location"])
    assert shell.status_code == 200
    assert "text/html" in shell.headers["content-type"]
    assert "Agent playground" in shell.text
    for asset in ("workspace.css", "workspace.js"):
        assert f"./{asset}" in shell.text
        assert client.get(f"/workspace/{asset}").status_code == 200

    assert client.get("/workspace/missing").status_code == 404
    assert client.get("/workspace/%2e%2e/api/main.py").status_code == 404
    assert client.get("/v1/health").status_code == 200
