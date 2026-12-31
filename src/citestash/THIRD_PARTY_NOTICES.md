# Third-party notices

CiteStash's own source uses the MIT license. Dependencies, tools, trained
data and native binaries carry their own terms. This inventory describes
the locked versions and the Windows x64 and Linux x86-64 artifacts reviewed
for the offline kit. An installed wheel and a complete preparation kit have
different contents.

**Before redistribution**, retain each package's copyright notices, licenses,
exceptions and attribution files. Review source and relinking obligations
for the exact binaries you ship. In particular the OCR dependency set
includes GPL and LGPL packages and Microsoft runtime files. This inventory
is not a source offer or clearance to republish the kit. Preserve the
original archives and consult their terms before sharing any copies.

## Browser application

The built assets include React 19.3.1, React DOM 19.3.1 and Scheduler
0.28.0. The following MIT notice covers these packages. The build uses
Vite 8.4.6 and Rolldown 1.6.0. Their MIT copyright lines are included
for generated runtime helpers.

- Vite — Copyright (c) 2019-present, VoidZero Inc. and Vite contributors
- Rolldown — Copyright (c) 2024-present VoidZero Inc. & Contributors

```text
MIT License

Copyright (c) Meta Platforms, Inc. and affiliates.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Python environment

Versions are pinned in `pyproject.toml`. The following groups reflect
wheel metadata. Keep the full license files under each distribution's
`.dist-info` directory and any additional notices in the package.

| Declared license | Packages |
| --- | --- |
| MIT | annotated-doc, annotated-types, anyio, attrs, et-xmlfile, FastAPI, h11, jsonschema, jsonschema-specifications, mcp, mcp-types, openpyxl, pydantic, pydantic-core, PyJWT, referencing, rpds-py, truststore, typing-inspection |
| BSD-3-Clause | click, httpcore2, idna, pycparser, pypdf, sse-starlette, Starlette, Uvicorn |
| BSD-3-Clause AND MIT | httpx2 |
| Apache-2.0 | opentelemetry-api, python-multipart |
| Apache-2.0 OR BSD-3-Clause | cryptography |
| MIT-0 | cffi |
| PSF / PSFL | defusedxml, pywin32 (Windows), typing-extensions (PSF-2.0) |
| MIT-CMU | Pillow |
| BSD-3-Clause, Apache-2.0 and dependency notices | pypdfium2 |

The interpreter is supplied separately under the [Python license](https://docs.python.org/3/license.html).
[SQLite](https://www.sqlite.org/copyright.html) comes with Python and is in
the public domain. Build and development packages include flit_core 4.2.0
(BSD-3-Clause with vendored Tomli under MIT), pip (MIT, including vendored
notices) and Ruff 0.17.8 (MIT). The separate OCR kit includes recognition data.

### Native components in wheels

- **pypdfium2 5.16.1** supplies PDFium (`pdfium.dll` or `libpdfium.so`).
  Preserve both `licenses/LICENSES` and `licenses/BUILD_LICENSES` from the
  wheel. The latter covers the PDFium Authors' BSD terms, the MIT notice
  for pdfium-binaries, and components such as FreeType, ICU, HarfBuzz,
  JPEG, PNG, OpenJPEG and zlib. Use the platform-specific files in the
  [binding distribution](https://github.com/pypdfium2-team/pypdfium2#licensing).
- **Pillow 13.0.0** includes native image codecs. Its composite
  `licenses/LICENSE` includes PIL and Pillow plus the bundled components
  for that build. These include Brotli, FreeType, HarfBuzz, Little CMS,
  libavif, libjpeg-turbo, libpng, libwebp, OpenJPEG, TIFF, XZ and zlib-ng
  on Windows. Check the Linux wheel separately for bundled shared libraries.
- **cryptography 51.0.1** wheels include [OpenSSL](https://openssl-library.org/source/license/)
  under separate terms (Apache-2.0 for OpenSSL 3). Keep the native
  extension notices for cffi, pydantic-core and rpds-py as well.
- **pywin32 312** includes Windows DLLs for Python COM and Win32 support.
  Retain its additional licenses, including Scintilla and MAPIStubLibrary.

## OCR bundle

The two OCR lockfiles in `tools/ocr` identify exact archives by URL and
SHA-256. The separate English model comes from
[tessdata_fast 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/blob/4.1.0/LICENSE)
under Apache-2.0. The [Tesseract engine](https://github.com/tesseract-ocr/tesseract/blob/5.5.6/LICENSE)
runs locally as a separate executable. Micromamba extracts the local packages
at setup. Keep its own bundled licenses, including its networking libraries.

These declarations come from the packages' `info/index.json` files. The
platform-independent certificate package appears once. Keep `info/licenses`
where provided. A package license may describe a wrapper or metapackage,
so check the payload separately. For example, review the
[Microsoft redistributable terms](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files)
for the VC runtime and SDK components, and the
[GCC Runtime Library Exception](https://www.gnu.org/licenses/gcc-exception-3.1.html)
for the marked GNU libraries.

| Package and version | Target | Package license |
| --- | --- | --- |
| _openmp_mutex 4.5 | linux-64 | BSD-3-Clause |
| bzip2 1.0.8 | Both | bzip2-1.0.6 |
| c-ares 1.34.9 | linux-64 | MIT |
| ca-certificates 2026.11.20 | Both | ISC |
| giflib 6.1.3 | Both | MIT |
| icu 79.1 | Both | MIT |
| keyutils 1.6.3 | linux-64 | LGPL-2.1-or-later |
| krb5 1.22.5 | Both | MIT |
| leptonica 1.87.0 | Both | BSD-2-Clause |
| lerc 4.3.0 | Both | Apache-2.0 |
| libarchive 3.8.12 | Both | BSD-2-Clause |
| libcurl 8.24.0 | Both | curl |
| libdeflate 1.27 | Both | MIT |
| libedit 3.1.20260512 | linux-64 | BSD-2-Clause |
| libev 4.33 | linux-64 | BSD-2-Clause OR GPL-2.0-or-later |
| libgcc 16.2.0 | linux-64 | GPL-3.0-only WITH GCC-exception-3.1 |
| libgomp 16.2.0 | linux-64 | GPL-3.0-only WITH GCC-exception-3.1 |
| libiconv 1.18 | Both | LGPL-2.1-only |
| libjpeg-turbo 3.2.2 | Both | IJG AND BSD-3-Clause AND Zlib |
| liblzma 5.8.5 | Both | 0BSD |
| libnghttp2 1.72.0 | linux-64 | MIT |
| libpng 1.6.59 | Both | zlib-acknowledgement |
| libpsl 0.23.3 | Both | MIT |
| libssh2 1.11.1 | Both | BSD-3-Clause |
| libstdcxx 16.2.0 | linux-64 | GPL-3.0-only WITH GCC-exception-3.1 |
| libtiff 4.7.2 | Both | HPND |
| libwebp-base 1.6.0 | Both | BSD-3-Clause |
| libxml2 2.15.4 | Both | MIT |
| libxml2-16 2.15.4 | Both | MIT |
| libzlib 1.3.2 | Both | Zlib |
| lz4-c 1.11.1 | Both | BSD-2-Clause |
| lzo 2.10 | Both | GPL-2.0-or-later |
| micromamba 2.10.0 | Both | BSD-3-Clause AND MIT AND OpenSSL |
| ncurses 6.6 | linux-64 | X11 AND BSD-3-Clause |
| openjpeg 2.5.4 | Both | BSD-2-Clause |
| openssl 3.6.5 | Both | Apache-2.0 |
| tesseract 5.5.6 | Both | Apache-2.0 |
| ucrt 10.0.28000.0 | win-64 | LicenseRef-MicrosoftWindowsSDK10 |
| vc 14.5 | win-64 | BSD-3-Clause |
| vc14_runtime 14.52.37029 | win-64 | LicenseRef-MicrosoftVisualCpp2015-2022Runtime |
| vcomp14 14.52.37029 | win-64 | LicenseRef-MicrosoftVisualCpp2015-2022Runtime |
| zstd 1.6.0 | Both | BSD-3-Clause |

## Build and browser verification tools

The npm lockfile records versions, integrity and platform variants.
The dependency cache can contain native binaries even though users
with a built wheel do not need Node.

| Package family | Declared terms |
| --- | --- |
| @oxc-project/types, @rolldown/pluginutils, Rolldown bindings, fdir, fsevents, nanoid, napi-windows-process-start-time, picomatch, postcss, tinyglobby | MIT |
| Lightning CSS and native variants | MPL-2.0 |
| Picocolors | ISC |
| source-map-js | BSD-3-Clause |
| detect-libc, @playwright/test, playwright, playwright-core | Apache-2.0 |

Keep the full Node.js and npm notices with any copied installation.
Playwright is a test runner. Its Apache license does not cover browser
downloads. Keep the browser's own notices and those for any bundled FFmpeg
build and operating-system libraries. Chrome is installed separately on
Windows. The optional Linux verification setup uses Chromium Headless Shell
and may include NSS (MPL-2.0), NSPR (MPL-2.0) and ALSA libraries
(LGPL-2.1-or-later). Use the exact distribution copyright files and
[FFmpeg build license](https://ffmpeg.org/legal.html) when preparing media.
The documentation GIF and PNGs contain synthetic examples and no executable
browser, codecs or fonts.
