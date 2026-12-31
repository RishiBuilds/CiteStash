import json
import os
import sys

MEMORY_BYTES = 512 * 1024 * 1024
MAX_OUTPUT = 16 * 1024 * 1024
ENCRYPTED = 2
TOO_MANY_PAGES = 3
OUTPUT_LIMIT = 4
MEMORY_LIMIT = 5
UNAVAILABLE = 6
CORRUPT = 7


def limit_memory():
    if os.name == "nt":
        from uuid import uuid4

        import win32api
        import win32job

        job = win32job.CreateJobObject(None, str(uuid4()))
        kind = win32job.JobObjectExtendedLimitInformation
        info = win32job.QueryInformationJobObject(job, kind)
        info["BasicLimitInformation"]["LimitFlags"] |= (
            win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        )
        info["ProcessMemoryLimit"] = MEMORY_BYTES
        win32job.SetInformationJobObject(job, kind, info)
        win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
        return job

    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = min(x for x in (soft, hard, MEMORY_BYTES) if x != resource.RLIM_INFINITY)
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def parse(max_pages, max_output):
    from io import BytesIO

    from pypdf import PdfReader
    from pypdf.errors import DependencyError, FileNotDecryptedError, PyPdfError

    try:
        with PdfReader(BytesIO(sys.stdin.buffer.read()), strict=True) as reader:
            if reader.is_encrypted:
                return ENCRYPTED
            count = len(reader.pages)
            if not count:
                return CORRUPT
            if count > max_pages:
                return TOO_MANY_PAGES
            pages = []
            for page in reader.pages:
                body = page.extract_text()
                unit = 1 if body.strip() else float(page.user_unit)
                record = json.dumps(
                    [body, unit], ensure_ascii=False, allow_nan=False
                ).encode()
                max_output -= len(record) + 1
                if max_output < 0:
                    return OUTPUT_LIMIT
                pages.append(record)
            for record in pages:
                sys.stdout.buffer.write(record + b"\n")
            return 0
    except (DependencyError, FileNotDecryptedError):
        return ENCRYPTED
    except MemoryError:
        return MEMORY_LIMIT
    except (
        PyPdfError,
        ValueError,
        TypeError,
        LookupError,
        OverflowError,
        RecursionError,
    ):
        return CORRUPT


if __name__ == "__main__":
    setup_errors = (OSError, ValueError, AttributeError, ImportError)
    if os.name == "nt":
        try:
            import pywintypes
        except ImportError:
            sys.exit(UNAVAILABLE)
        setup_errors += (pywintypes.error,)
    try:
        _job = limit_memory()
    except setup_errors:
        sys.exit(UNAVAILABLE)
    sys.exit(parse(int(sys.argv[1]), int(sys.argv[2])))
