import math
import sys
from contextlib import closing

from .pdf_worker import limit_memory

PIXEL_LIMIT = 2


def main() -> int:
    import pypdfium2 as pdfium

    number, count, dpi, pixel_budget = map(int, sys.argv[1:5])
    scale = dpi * float(sys.argv[5]) / 72
    with pdfium.PdfDocument(sys.stdin.buffer.read()) as doc:
        if len(doc) != count:
            return 1
        with closing(doc[number - 1]) as page:
            width, height = (math.ceil(x * scale) for x in page.get_size())
            if min(width, height) <= 0 or width * height > pixel_budget:
                return PIXEL_LIMIT
            with closing(page.render(scale=scale, grayscale=True)) as bitmap:
                if (bitmap.width, bitmap.height) != (width, height):
                    return 1
                with bitmap.to_pil() as image:
                    image.save(sys.stdout.buffer, format="PNG")
    return 0


if __name__ == "__main__":
    _job = limit_memory()
    sys.exit(main())
