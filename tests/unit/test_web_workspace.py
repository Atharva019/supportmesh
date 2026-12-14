"""The browser workspace is served by the normal API application."""

from fastapi.testclient import TestClient

from supportmesh.api.main import create_app


def test_workspace_serves_its_shell_and_assets() -> None:
    client = TestClient(create_app())

    home = client.get("/", follow_redirects=False)
    assert home.status_code == 200
    assert "How it works" in home.text
    assert "About SupportMesh" in home.text
    assert 'href="/setup"' in home.text
    assert client.get("/setup").status_code == 200
    assert client.get("/workspace/site.css").status_code == 200
    assert client.get("/workspace/setup.js").status_code == 200
    legacy_chat = client.get("/?view=chat", follow_redirects=False)
    assert legacy_chat.status_code == 307
    assert legacy_chat.headers["location"] == "/demo"
    assert client.get("/demo").status_code == 200

    shell = client.get("/workspace/")
    assert shell.status_code == 200
    assert "text/html" in shell.headers["content-type"]
    assert "Agent playground" in shell.text
    for asset in ("workspace.css", "workspace.js"):
        assert f"/workspace/{asset}" in shell.text
        assert client.get(f"/workspace/{asset}").status_code == 200

    assert client.get("/workspace/missing").status_code == 404
    assert client.get("/workspace/%2e%2e/api/main.py").status_code == 404
    assert client.get("/v1/health").status_code == 200
