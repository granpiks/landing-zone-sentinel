"""Client-side handler for Claude's memory tool (memory_20250818), backed by
a blob container. The model sees a /memories directory; each file is one blob
whose name is the path below /memories.

Return strings follow the reference behavior documented at
platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass

from .blobstore import BlobStore

ROOT = "/memories"
MAX_FILE_BYTES = 100_000
MAX_VIEW_CHARS = 16_000


@dataclass
class ToolOutcome:
    content: str
    is_error: bool = False


class PathError(ValueError):
    pass


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("", "K", "M", "G"):
        if value < 1024 or unit == "G":
            return f"{value:.1f}{unit}" if unit else f"{int(value)}"
        value /= 1024
    return str(size)


def to_key(path: object) -> str:
    """Map a /memories path to a blob name ("" for the root).

    Rejects anything that could escape the memory directory."""
    if not isinstance(path, str) or not path:
        raise PathError("Error: a path under /memories is required")
    lowered = path.lower()
    if "\\" in path or "%2e" in lowered or "%2f" in lowered or "\x00" in path:
        raise PathError(f"Error: invalid path {path}")
    if any(part == ".." for part in path.split("/")):
        raise PathError(f"Error: path traversal is not allowed: {path}")
    normalized = posixpath.normpath(path)
    if normalized == ROOT:
        return ""
    if not normalized.startswith(ROOT + "/"):
        raise PathError(f"Error: memory paths must start with {ROOT}")
    return normalized[len(ROOT) + 1 :]


def to_path(key: str) -> str:
    return ROOT if not key else f"{ROOT}/{key}"


class MemoryTool:
    def __init__(self, store: BlobStore) -> None:
        self.store = store

    # -- helpers -----------------------------------------------------------

    def _is_file(self, key: str) -> bool:
        return bool(key) and self.store.read(key) is not None

    def _children(self, key: str) -> list[tuple[str, int]]:
        prefix = f"{key}/" if key else ""
        return self.store.list(prefix)

    def _is_dir(self, key: str) -> bool:
        return key == "" or bool(self._children(key))

    # -- dispatcher --------------------------------------------------------

    def execute(self, command_input: dict) -> ToolOutcome:
        command = command_input.get("command")
        handler = getattr(self, f"_cmd_{command}", None)
        if handler is None:
            return ToolOutcome(f"Error: unknown command {command}", True)
        try:
            return handler(command_input)
        except PathError as exc:
            return ToolOutcome(str(exc), True)

    # -- commands ----------------------------------------------------------

    def _cmd_view(self, args: dict) -> ToolOutcome:
        path = args.get("path")
        key = to_key(path)
        if self._is_file(key):
            text = self.store.read(key) or ""
            lines = text.split("\n")
            if text.endswith("\n"):
                lines = lines[:-1]
            start, end = 1, len(lines)
            view_range = args.get("view_range")
            if view_range:
                start = max(1, int(view_range[0]))
                end = len(lines) if int(view_range[1]) == -1 else min(len(lines), int(view_range[1]))
            numbered = "\n".join(f"{n:6d}\t{lines[n - 1]}" for n in range(start, end + 1))
            if len(numbered) > MAX_VIEW_CHARS:
                numbered = numbered[:MAX_VIEW_CHARS] + "\n... (truncated, use view_range)"
            return ToolOutcome(f"Here's the content of {path} with line numbers:\n{numbered}")

        if self._is_dir(key):
            entries = self._children(key)
            total = sum(size for _, size in entries)
            rows = [f"{_human_size(total)}\t{to_path(key)}"]
            seen_dirs: set[str] = set()
            base_depth = 0 if not key else key.count("/") + 1
            for name, size in entries:
                relative = name.split("/")[base_depth:]
                if any(part.startswith(".") for part in relative):
                    continue
                if len(relative) > 2:
                    relative = relative[:2]
                    dir_key = "/".join(name.split("/")[: base_depth + 2])
                    if dir_key not in seen_dirs:
                        seen_dirs.add(dir_key)
                        rows.append(f"-\t{to_path(dir_key)}")
                    continue
                if len(relative) == 2:
                    dir_key = "/".join(name.split("/")[: base_depth + 1])
                    if dir_key not in seen_dirs:
                        seen_dirs.add(dir_key)
                        rows.append(f"-\t{to_path(dir_key)}")
                rows.append(f"{_human_size(size)}\t{to_path(name)}")
            header = (
                f"Here're the files and directories up to 2 levels deep in {to_path(key)}, "
                "excluding hidden items and node_modules:"
            )
            return ToolOutcome(header + "\n" + "\n".join(rows))

        return ToolOutcome(f"The path {path} does not exist. Please provide a valid path.", True)

    def _write_checked(self, key: str, text: str) -> ToolOutcome | None:
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            return ToolOutcome(
                f"Error: memory files are capped at {MAX_FILE_BYTES} bytes; keep notes concise.", True
            )
        self.store.write(key, text, "text/markdown; charset=utf-8")
        return None

    def _cmd_create(self, args: dict) -> ToolOutcome:
        path = args.get("path")
        key = to_key(path)
        if not key:
            return ToolOutcome("Error: cannot create a file at the memory root", True)
        if self._children(key):
            return ToolOutcome(f"Error: {path} is a directory", True)
        error = self._write_checked(key, str(args.get("file_text", "")))
        return error or ToolOutcome(f"File created successfully at: {path}")

    def _cmd_str_replace(self, args: dict) -> ToolOutcome:
        path = args.get("path")
        key = to_key(path)
        if not self._is_file(key):
            return ToolOutcome(f"Error: The path {path} does not exist. Please provide a valid path.", True)
        text = self.store.read(key) or ""
        old, new = str(args.get("old_str", "")), str(args.get("new_str") or "")
        count = text.count(old) if old else 0
        if count == 0:
            return ToolOutcome(
                f"No replacement was performed, old_str `{old}` did not appear verbatim in {path}.", True
            )
        if count > 1:
            lines = [n for n, line in enumerate(text.split("\n"), 1) if old.split("\n")[0] in line]
            return ToolOutcome(
                f"No replacement was performed. Multiple occurrences of old_str `{old}` in lines: "
                f"{lines}. Please ensure it is unique",
                True,
            )
        error = self._write_checked(key, text.replace(old, new, 1))
        return error or ToolOutcome("The memory file has been edited.")

    def _cmd_insert(self, args: dict) -> ToolOutcome:
        path = args.get("path")
        key = to_key(path)
        if not self._is_file(key):
            return ToolOutcome(f"Error: The path {path} does not exist", True)
        lines = (self.store.read(key) or "").split("\n")
        try:
            at = int(args.get("insert_line", -1))
        except (TypeError, ValueError):
            at = -1
        if at < 0 or at > len(lines):
            return ToolOutcome(
                f"Error: Invalid `insert_line` parameter: {args.get('insert_line')}. "
                f"It should be within the range of lines of the file: [0, {len(lines)}]",
                True,
            )
        lines.insert(at, str(args.get("insert_text", "")).rstrip("\n"))
        error = self._write_checked(key, "\n".join(lines))
        return error or ToolOutcome(f"The file {path} has been edited.")

    def _cmd_delete(self, args: dict) -> ToolOutcome:
        path = args.get("path")
        key = to_key(path)
        if not key:
            return ToolOutcome("Error: the /memories directory itself cannot be deleted", True)
        if self._is_file(key):
            self.store.delete(key)
            return ToolOutcome(f"Successfully deleted {path}")
        children = self._children(key)
        if children:
            for name, _ in children:
                self.store.delete(name)
            return ToolOutcome(f"Successfully deleted {path}")
        return ToolOutcome(f"Error: The path {path} does not exist", True)

    def _cmd_rename(self, args: dict) -> ToolOutcome:
        old_path, new_path = args.get("old_path"), args.get("new_path")
        old_key, new_key = to_key(old_path), to_key(new_path)
        if not old_key:
            return ToolOutcome("Error: the /memories directory itself cannot be renamed", True)
        if not new_key:
            return ToolOutcome("Error: cannot rename onto the memory root", True)
        if self._is_file(new_key) or self._children(new_key):
            return ToolOutcome(f"Error: The destination {new_path} already exists", True)
        if self._is_file(old_key):
            moves = [(old_key, new_key)]
        else:
            moves = [(name, new_key + name[len(old_key):]) for name, _ in self._children(old_key)]
            if not moves:
                return ToolOutcome(f"Error: The path {old_path} does not exist", True)
        for source, target in moves:
            self.store.write(target, self.store.read(source) or "", "text/markdown; charset=utf-8")
            self.store.delete(source)
        return ToolOutcome(f"Successfully renamed {old_path} to {new_path}")
