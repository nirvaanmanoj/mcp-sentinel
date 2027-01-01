import pytest
from httpx2 import ASGITransport, AsyncClient

from sentinel_sandbox.filesystem import (
    MAX_FILE_CHARACTERS,
    MAX_FILES,
    FileError,
    VirtualFilesystem,
)
from sentinel_sandbox.server import create_app
from tests.conftest import TOOL_SERVER_TOKEN


def test_files_can_be_listed_read_written_and_deleted() -> None:
    files = VirtualFilesystem({"/a/one.txt": "1", "/a/b/two.txt": "2"})
    assert files.list("/") == ["a/"]
    assert files.list("/a") == ["b/", "one.txt"]
    files.write("/a/one.txt", "changed")
    assert files.read("/a/one.txt") == "changed"
    files.delete("/a/b/two.txt")
    assert files.list("/a") == ["one.txt"]


@pytest.mark.parametrize(
    "path",
    [
        "",
        "relative.txt",
        "/a/../a/one.txt",
        "/../../etc/passwd",
        "/./a/one.txt",
        "//a/one.txt",
        "/a//one.txt",
        "/a/one.txt/",
        "\\a\\one.txt",
        "/a/one.txt\x00",
        "/a/one.txt\n",
        "/" + "x" * 300,
    ],
)
def test_ambiguous_paths_are_refused_by_every_operation(path: str) -> None:
    files = VirtualFilesystem({"/a/one.txt": "1"})
    for operation in (files.list, files.read, files.delete, lambda p: files.write(p, "x")):
        with pytest.raises(FileError):
            operation(path)
    assert files.read("/a/one.txt") == "1"


def test_host_files_are_invisible() -> None:
    with pytest.raises(FileError, match="No such file"):
        VirtualFilesystem().read("/etc/passwd")


@pytest.mark.parametrize("path", ["/", "/a", "/a/one.txt/child"])
def test_files_and_directories_cannot_replace_each_other(path: str) -> None:
    with pytest.raises(FileError):
        VirtualFilesystem({"/a/one.txt": "1"}).write(path, "x")


def test_size_limits() -> None:
    files = VirtualFilesystem({f"/{n}": "" for n in range(MAX_FILES)})
    with pytest.raises(FileError, match="full"):
        files.write("/another", "")
    files.write("/0", "overwriting is still fine")
    with pytest.raises(FileError, match="longer"):
        files.write("/0", "x" * (MAX_FILE_CHARACTERS + 1))


@pytest.mark.anyio
@pytest.mark.parametrize("token", [None, "wrong", TOOL_SERVER_TOKEN + "x"])
async def test_sandbox_refuses_callers_other_than_the_gateway(token: str | None) -> None:
    app = create_app(TOOL_SERVER_TOKEN)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/mcp", headers=headers, json={})).status_code == 401
        assert (await client.get("/health/live")).status_code == 200


def test_sandbox_will_not_start_without_a_strong_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOOL_SERVER_TOKEN", raising=False)
    for token in (None, "short"):
        with pytest.raises(RuntimeError, match="TOOL_SERVER_TOKEN"):
            create_app(token)
