"""Isolated, resource-limited PDF reader. Only page text leaves this process."""

import io
import json
import resource
import sys


def main() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2, 384 * 1024**2))
    resource.setrlimit(resource.RLIMIT_DATA, (128 * 1024**2, 128 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()), strict=True)
    if reader.is_encrypted or len(reader.pages) > 200:
        sys.exit(1)
    pages: list[str] = []
    length = 0
    for page in reader.pages:
        body = page.extract_text().strip()
        length += len(body) + 2
        if length > 100002:
            sys.exit(2)
        pages.append(body)
    sys.stdout.write(json.dumps(pages))


if __name__ == "__main__":
    main()
