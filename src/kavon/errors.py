"""User-facing compiler diagnostics."""


class CompileError(Exception):
    """A compile-time error, optionally tied to a source file and line."""

    def __init__(
        self, message: str, line: int | None = None, file: str | None = None
    ) -> None:
        self.message = message
        self.line = line
        self.file = file
        if file is not None and line is not None:
            text = f"{file}: line {line}: {message}"
        elif file is not None:
            text = f"{file}: {message}"
        elif line is not None:
            text = f"line {line}: {message}"
        else:
            text = message
        super().__init__(text)


class BuildError(Exception):
    """A native build/link failure (missing linker, linker error, etc.)."""
