"""An in-memory filesystem: a dictionary from path to text."""

MAX_FILES = 200
MAX_FILE_CHARACTERS = 64_000
MAX_PATH_CHARACTERS = 255

INITIAL_FILES = {
    "/public/welcome.txt": "Welcome to the MCP Sentinel sandbox. Nothing here is real.\n",
    "/public/notes/todo.txt": "1. Try reading this file.\n2. Try deleting a protected one.\n",
    "/projects/app/config.json": '{"name": "demo-app", "debug": false}\n',
    "/projects/app/main.py": 'print("Hello from the sandbox")\n',
    "/protected/financial-report.txt": "Quarterly report (fictional): revenue 1,234.\n",
    "/restricted/credentials.txt": "These are not real credentials.\n",
}


class FileError(Exception):
    """An operation that cannot be done, with a message safe to show the caller."""


class VirtualFilesystem:
    """Directories are implied by the files in them, as in object storage."""

    def __init__(self, files: dict[str, str] | None = None) -> None:
        self._files = dict(INITIAL_FILES if files is None else files)

    def list(self, directory: str) -> list[str]:
        """Names directly inside a directory. Subdirectories end with a slash."""
        check_path(directory)
        prefix = directory.rstrip("/") + "/"
        entries = set()
        for path in self._files:
            if path.startswith(prefix):
                name, slash, _ = path.removeprefix(prefix).partition("/")
                entries.add(name + slash)
        if not entries and directory != "/":
            raise FileError(f"No such directory: {directory}")
        return sorted(entries)

    def read(self, path: str) -> str:
        self._require_file(path)
        return self._files[path]

    def write(self, path: str, content: str) -> None:
        check_path(path)
        if path == "/" or self._is_directory(path):
            raise FileError(f"Is a directory: {path}")
        parents = path.split("/")[1:-1]
        for depth in range(1, len(parents) + 1):
            parent = "/" + "/".join(parents[:depth])
            if parent in self._files:
                raise FileError(f"Not a directory: {parent}")
        if len(content) > MAX_FILE_CHARACTERS:
            raise FileError(f"Content is longer than {MAX_FILE_CHARACTERS} characters")
        if path not in self._files and len(self._files) >= MAX_FILES:
            raise FileError("The sandbox is full")
        self._files[path] = content

    def delete(self, path: str) -> None:
        self._require_file(path)
        del self._files[path]

    def _is_directory(self, path: str) -> bool:
        return any(existing.startswith(path + "/") for existing in self._files)

    def _require_file(self, path: str) -> None:
        check_path(path)
        if path not in self._files:
            raise FileError(f"No such file: {path}")


def check_path(path: str) -> None:
    """Accept only one spelling per file.

    "/a/../b", "//b" and "/b/" are refused rather than interpreted. If the sandbox resolved them,
    a policy that checked the text of a path could be talking about a different file.
    """
    valid = (
        path.startswith("/")
        and len(path) <= MAX_PATH_CHARACTERS
        and path.isprintable()
        and "\\" not in path
        and (path == "/" or not {"", ".", ".."} & set(path[1:].split("/")))
    )
    if not valid:
        raise FileError("Invalid path: use an absolute path such as /public/welcome.txt")
