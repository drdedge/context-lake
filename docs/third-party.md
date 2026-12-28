# Third-party packages

Written by `python scripts/third_party.py`; do not edit by hand. The licence is what each package says about itself. What the base images bring (Debian, Python and Node) is not listed: scan the built image for that. The hosted agents need no packages, unless you add the optional `anthropic` library.

## Files kept in this repository

| Package | Version | Licence | Where |
|---|---|---|---|
| swagger-ui-dist | 5.36.0 | Apache-2.0 | the image, for `/docs` |
| English word list | see its licence file | [its own terms](../tests/fixtures/english-words.LICENSE.txt) | tests only |

## Installed with the operating system

| Package | Version | Licence | Where |
|---|---|---|---|
| ripgrep | from the base image or Debian | MIT or Unlicense | the image |

## Python

| Package | Version | Licence | Where |
|---|---|---|---|
| aiofile | 3.14.0 | Apache-2.0 | the image |
| aiosqlite | 0.22.1 | MIT License | the image |
| annotated-doc | 0.0.7 | MIT | the image |
| annotated-types | 0.8.0 | MIT | the image |
| anyio | 4.16.0 | MIT | the image |
| attrs | 26.1.0 | MIT | the image |
| beartype | 0.23.1 | MIT | the image |
| cachetools | 8.0.5 | MIT | the image |
| caio | 1.0.0 | Apache-2.0 | the image |
| certifi | 2026.11.20 | Mozilla Public License 2.0 (MPL 2.0) | the image |
| cffi | 2.1.1 | MIT-0 | the image |
| click | 8.5.1 | BSD-3-Clause | the image |
| colorama | 0.4.6 | not installed here (another system) | not in the image |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause | the image |
| cyclopts | 5.9.0 | Apache-2.0 | the image |
| dnspython | 2.9.2 | ISC | the image |
| docstring-parser | 0.18.0 | MIT License | the image |
| email-validator | 2.4.0 | The Unlicense (Unlicense) | the image |
| exceptiongroup | 1.3.2 | MIT License | the image |
| fastapi | 0.168.4 | MIT | the image |
| fastmcp | 4.2.11 | Apache-2.0 | the image |
| fastmcp-slim | 4.2.11 | Apache-2.0 | the image |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | the image |
| griffelib | 2.5.0 | ISC | the image |
| h11 | 0.16.0 | MIT License | the image |
| httpcore | 1.0.9 | BSD-3-Clause | the image |
| httpcore2 | 2.18.1 | BSD-3-Clause | the image |
| httpx | 0.29.0 | BSD-3-Clause | the image |
| httpx2 | 2.18.1 | BSD-3-Clause | the image |
| httpx2-jsfetch | 1.0 | not installed here (another system) | not in the image |
| hypothesis | 6.177.3 | MPL-2.0 | tests only |
| idna | 3.22 | BSD-3-Clause | the image |
| iniconfig | 2.3.1 | MIT | tests only |
| joserfc | 1.8.0 | BSD License | the image |
| jsonref | 1.1.0 | MIT | the image |
| jsonschema | 4.26.0 | MIT | the image |
| jsonschema-path | 0.5.0 | Apache Software License | the image |
| jsonschema-specifications | 2025.9.1 | MIT | the image |
| markdown-it-py | 4.4.0 | MIT License | the image |
| mcp | 2.4.1 | MIT License | the image |
| mcp-types | 2.4.1 | MIT License | the image |
| mdurl | 0.1.2 | MIT License | the image |
| openapi-pydantic | 0.6.0 | MIT License | the image |
| opentelemetry-api | 1.46.2 | Apache-2.0 | the image |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | the image |
| pathable | 0.6.0 | Apache Software License | the image |
| platformdirs | 4.16.0 | MIT | the image |
| pluggy | 1.7.0 | MIT License | tests only |
| psycopg | 3.3.10 | LGPL-3.0-only | `postgres` only |
| psycopg-binary | 3.3.10 | LGPL-3.0-only | `postgres` only |
| py-key-value-aio | 0.5.0 | Apache-2.0 | the image |
| pycparser | 3.12 | BSD-3-Clause | the image |
| pydantic | 2.14.4 | MIT | the image |
| pydantic-core | 2.50.5 | MIT | the image |
| pydantic-settings | 2.16.4 | MIT | the image |
| pygments | 2.21.1 | BSD-2-Clause | the image |
| pyjwt | 2.15.1 | MIT | the image |
| pypdf | 7.4.2 | BSD-3-Clause | tests only |
| pyperclip | 1.11.0 | BSD License | the image |
| pytest | 9.2.0 | MIT | tests only |
| pytest-asyncio | 1.5.0 | Apache-2.0 | tests only |
| python-dotenv | 1.2.4 | BSD-3-Clause | the image |
| python-multipart | 0.0.37 | Apache-2.0 | the image |
| pywin32 | 312 | not installed here (another system) | not in the image |
| pyyaml | 6.0.5 | MIT License | the image |
| referencing | 0.37.0 | MIT | the image |
| rich | 15.0.0 | MIT License | the image |
| rich-rst | 2.2.0 | MIT | the image |
| rpds-py | 2026.9.1 | MIT | the image |
| sortedcontainers | 2.4.0 | Apache Software License | tests only |
| sqlalchemy | 2.1.10 | MIT | the image |
| sse-starlette | 4.0.1 | BSD-3-Clause | the image |
| starlette | 1.11.2 | BSD-3-Clause | the image |
| truststore | 0.10.5 | MIT | the image |
| typing-extensions | 4.16.0 | PSF-2.0 | the image |
| typing-inspection | 0.4.5 | MIT | the image |
| tzdata | 2026.6 | not installed here (another system) | not in the image |
| uncalled-for | 0.7.0 | MIT | the image |
| uvicorn | 0.58.0 | BSD-3-Clause | the image |
| watchfiles | 1.3.0 | MIT License | the image |
| websockets | 17.4 | BSD-3-Clause | the image |

## JavaScript

| Package | Version | Licence | Where |
|---|---|---|---|
| @alloc/quick-lru | 5.3.0 | MIT | build and tests only |
| @axe-core/playwright | 4.14.0 | MPL-2.0 | tests only |
| @babel/code-frame | 7.29.7 | MIT | build and tests only |
| @babel/compat-data | 7.29.7 | MIT | build and tests only |
| @babel/core | 7.29.13 | MIT | build and tests only |
| @babel/generator | 7.29.15 | MIT | build and tests only |
| @babel/helper-compilation-targets | 7.29.13 | MIT | build and tests only |
| @babel/helper-globals | 7.29.7 | MIT | build and tests only |
| @babel/helper-module-imports | 7.29.7 | MIT | build and tests only |
| @babel/helper-module-transforms | 7.29.14 | MIT | build and tests only |
| @babel/helper-plugin-utils | 7.29.7 | MIT | build and tests only |
| @babel/helper-string-parser | 7.29.15 | MIT | build and tests only |
| @babel/helper-validator-identifier | 7.29.7 | MIT | build and tests only |
| @babel/helper-validator-option | 7.29.7 | MIT | build and tests only |
| @babel/helpers | 7.29.15 | MIT | build and tests only |
| @babel/parser | 7.29.15 | MIT | build and tests only |
| @babel/plugin-transform-react-jsx-self | 7.29.7 | MIT | build and tests only |
| @babel/plugin-transform-react-jsx-source | 7.29.7 | MIT | build and tests only |
| @babel/template | 7.29.7 | MIT | build and tests only |
| @babel/traverse | 7.29.15 | MIT | build and tests only |
| @babel/types | 7.29.15 | MIT | build and tests only |
| @esbuild/aix-ppc64 | 0.25.12 | MIT | build and tests only |
| @esbuild/android-arm | 0.25.12 | MIT | build and tests only |
| @esbuild/android-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/android-x64 | 0.25.12 | MIT | build and tests only |
| @esbuild/darwin-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/darwin-x64 | 0.25.12 | MIT | build and tests only |
| @esbuild/freebsd-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/freebsd-x64 | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-arm | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-ia32 | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-loong64 | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-mips64el | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-ppc64 | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-riscv64 | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-s390x | 0.25.12 | MIT | build and tests only |
| @esbuild/linux-x64 | 0.25.12 | MIT | build and tests only |
| @esbuild/netbsd-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/netbsd-x64 | 0.25.12 | MIT | build and tests only |
| @esbuild/openbsd-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/openbsd-x64 | 0.25.12 | MIT | build and tests only |
| @esbuild/openharmony-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/sunos-x64 | 0.25.12 | MIT | build and tests only |
| @esbuild/win32-arm64 | 0.25.12 | MIT | build and tests only |
| @esbuild/win32-ia32 | 0.25.12 | MIT | build and tests only |
| @esbuild/win32-x64 | 0.25.12 | MIT | build and tests only |
| @fontsource-variable/inter | 5.3.2 | OFL-1.1 | the web app |
| @jridgewell/gen-mapping | 0.3.13 | MIT | build and tests only |
| @jridgewell/remapping | 2.3.5 | MIT | build and tests only |
| @jridgewell/resolve-uri | 3.1.3 | MIT | build and tests only |
| @jridgewell/sourcemap-codec | 1.6.0 | MIT | build and tests only |
| @jridgewell/trace-mapping | 0.3.31 | MIT | build and tests only |
| @nodelib/fs.scandir | 2.1.5 | MIT | build and tests only |
| @nodelib/fs.stat | 2.0.5 | MIT | build and tests only |
| @nodelib/fs.walk | 1.2.8 | MIT | build and tests only |
| @playwright/test | 1.65.1 | Apache-2.0 | tests only |
| @rolldown/pluginutils | 1.0.0-beta.27 | MIT | build and tests only |
| @rollup/rollup-android-arm-eabi | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-android-arm64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-android-x64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-darwin-arm64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-darwin-x64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-freebsd-arm64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-freebsd-x64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-arm-gnueabihf | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-arm-musleabihf | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-arm64-gnu | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-arm64-musl | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-loong64-gnu | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-loong64-musl | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-ppc64-gnu | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-ppc64-musl | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-riscv64-gnu | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-riscv64-musl | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-s390x-gnu | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-x64-gnu | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-linux-x64-musl | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-openbsd-x64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-openharmony-arm64 | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-win32-arm64-msvc | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-win32-ia32-msvc | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-win32-x64-gnu | 4.68.8 | MIT | build and tests only |
| @rollup/rollup-win32-x64-msvc | 4.68.8 | MIT | build and tests only |
| @types/babel__core | 7.20.5 | MIT | build and tests only |
| @types/babel__generator | 7.27.0 | MIT | build and tests only |
| @types/babel__template | 7.4.4 | MIT | build and tests only |
| @types/babel__traverse | 7.28.0 | MIT | build and tests only |
| @types/chai | 5.2.3 | MIT | build and tests only |
| @types/d3-force | 3.0.10 | MIT | build and tests only |
| @types/d3-polygon | 3.0.2 | MIT | build and tests only |
| @types/deep-eql | 4.0.2 | MIT | build and tests only |
| @types/estree | 1.0.10 | MIT | build and tests only |
| @types/node | 26.6.6 | MIT | tests only |
| @types/prop-types | 15.7.15 | MIT | build and tests only |
| @types/react | 18.3.31 | MIT | build and tests only |
| @types/react-dom | 18.3.7 | MIT | build and tests only |
| @vitejs/plugin-react | 4.7.0 | MIT | build and tests only |
| @vitest/mocker | 5.1.2 | MIT | build and tests only |
| @vitest/spy | 5.1.2 | MIT | build and tests only |
| any-promise | 1.3.0 | MIT | build and tests only |
| anymatch | 3.1.3 | ISC | build and tests only |
| arg | 5.0.2 | MIT | build and tests only |
| assertion-error | 2.0.1 | MIT | build and tests only |
| autoprefixer | 10.7.0 | MIT | build and tests only |
| axe-core | 4.14.1 | MPL-2.0 | tests only |
| baseline-browser-mapping | 2.11.39 | Apache-2.0 | build and tests only |
| binary-extensions | 2.3.0 | MIT | build and tests only |
| braces | 3.0.3 | MIT | build and tests only |
| browserslist | 4.29.6 | MIT | build and tests only |
| camelcase-css | 2.0.1 | MIT | build and tests only |
| caniuse-lite | 1.0.30001826 | CC-BY-4.0 | build and tests only |
| chai | 6.3.0 | MIT | build and tests only |
| chokidar | 3.6.0 | MIT | build and tests only |
| commander | 4.1.1 | MIT | build and tests only |
| convert-source-map | 2.0.0 | MIT | build and tests only |
| csstype | 3.2.4 | MIT | build and tests only |
| d3-dispatch | 3.0.2 | ISC | the web app |
| d3-force | 3.0.1 | ISC | the web app |
| d3-polygon | 3.0.2 | ISC | the web app |
| d3-quadtree | 3.0.2 | ISC | the web app |
| d3-timer | 3.0.2 | ISC | the web app |
| debug | 4.4.3 | MIT | build and tests only |
| didyoumean | 1.2.2 | Apache-2.0 | build and tests only |
| dlv | 1.1.3 | MIT | build and tests only |
| electron-to-chromium | 1.5.492 | ISC | build and tests only |
| es-errors | 1.3.0 | MIT | build and tests only |
| es-module-lexer | 2.3.2 | MIT | build and tests only |
| esbuild | 0.25.12 | MIT | build and tests only |
| escalade | 3.2.0 | MIT | build and tests only |
| estree-walker | 3.0.3 | MIT | build and tests only |
| events | 3.3.0 | MIT | the web app |
| expect-type | 1.4.0 | Apache-2.0 | build and tests only |
| fast-glob | 3.3.3 | MIT | build and tests only |
| fastq | 1.20.3 | ISC | build and tests only |
| fdir | 6.5.0 | MIT | build and tests only |
| fill-range | 7.1.1 | MIT | build and tests only |
| fraction.js | 5.3.4 | MIT | build and tests only |
| fsevents | 2.3.3 | MIT | build and tests only |
| function-bind | 1.1.2 | MIT | build and tests only |
| gensync | 1.0.0-beta.2 | MIT | build and tests only |
| glob-parent | 5.1.2 | ISC | build and tests only |
| glob-parent | 6.0.2 | ISC | build and tests only |
| graphology | 0.26.0 | MIT | the web app |
| graphology-communities-louvain | 2.0.2 | MIT | the web app |
| graphology-indices | 0.17.1 | MIT | the web app |
| graphology-types | 0.24.8 | MIT | the web app |
| graphology-utils | 2.5.2 | MIT | the web app |
| hasown | 2.0.4 | MIT | build and tests only |
| is-binary-path | 2.1.0 | MIT | build and tests only |
| is-core-module | 2.18.0 | MIT | build and tests only |
| is-extglob | 2.1.1 | MIT | build and tests only |
| is-glob | 4.0.3 | MIT | build and tests only |
| is-number | 7.0.0 | MIT | build and tests only |
| jiti | 1.21.7 | MIT | build and tests only |
| js-tokens | 4.0.0 | MIT | the web app |
| jsesc | 3.1.0 | MIT | build and tests only |
| json5 | 2.2.3 | MIT | build and tests only |
| lilconfig | 3.1.5 | MIT | build and tests only |
| lines-and-columns | 1.2.4 | MIT | build and tests only |
| loose-envify | 1.4.0 | MIT | the web app |
| lru-cache | 5.1.1 | ISC | build and tests only |
| lucide-react | 0.475.0 | ISC | the web app |
| magic-string | 1.5.3 | MIT | build and tests only |
| merge2 | 1.4.1 | MIT | build and tests only |
| micromatch | 4.0.8 | MIT | build and tests only |
| mnemonist | 0.39.8 | MIT | the web app |
| ms | 2.1.3 | MIT | build and tests only |
| mz | 2.7.0 | MIT | build and tests only |
| nanoid | 3.3.20 | MIT | build and tests only |
| node-releases | 2.0.65 | MIT | build and tests only |
| normalize-path | 3.0.0 | MIT | build and tests only |
| object-assign | 4.1.1 | MIT | build and tests only |
| object-hash | 3.0.0 | MIT | build and tests only |
| obliterator | 2.0.5 | MIT | the web app |
| obug | 3.0.0 | MIT | build and tests only |
| pandemonium | 2.4.1 | MIT | the web app |
| path-parse | 1.0.7 | MIT | build and tests only |
| picocolors | 1.1.1 | ISC | build and tests only |
| picomatch | 2.3.2 | MIT | build and tests only |
| picomatch | 4.0.7 | MIT | build and tests only |
| pirates | 4.0.7 | MIT | build and tests only |
| playwright | 1.65.1 | Apache-2.0 | tests only |
| playwright-core | 1.65.1 | Apache-2.0 | tests only |
| postcss | 8.5.33 | MIT | build and tests only |
| postcss-import | 15.1.0 | MIT | build and tests only |
| postcss-js | 4.1.0 | MIT | build and tests only |
| postcss-load-config | 6.0.1 | MIT | build and tests only |
| postcss-nested | 6.2.0 | MIT | build and tests only |
| postcss-selector-parser | 6.1.6 | MIT | build and tests only |
| postcss-value-parser | 4.2.0 | MIT | build and tests only |
| queue-microtask | 1.2.3 | MIT | build and tests only |
| react | 18.3.1 | MIT | the web app |
| react-dom | 18.3.1 | MIT | the web app |
| react-refresh | 0.17.0 | MIT | build and tests only |
| read-cache | 1.0.2 | MIT | build and tests only |
| readdirp | 3.6.0 | MIT | build and tests only |
| resolve | 1.22.14 | MIT | build and tests only |
| reusify | 1.1.0 | MIT | build and tests only |
| rollup | 4.68.8 | MIT | build and tests only |
| run-parallel | 1.2.0 | MIT | build and tests only |
| scheduler | 0.23.2 | MIT | the web app |
| semver | 6.3.2 | ISC | build and tests only |
| source-map-js | 1.2.4 | BSD-3-Clause | build and tests only |
| std-env | 4.3.0 | MIT | build and tests only |
| sucrase | 3.35.1 | MIT | build and tests only |
| supports-preserve-symlinks-flag | 1.0.0 | MIT | build and tests only |
| tailwindcss | 3.4.19 | MIT | build and tests only |
| thenify | 3.3.1 | MIT | build and tests only |
| thenify-all | 1.6.0 | MIT | build and tests only |
| tinybench | 6.2.6 | MIT | build and tests only |
| tinyexec | 1.6.0 | MIT | build and tests only |
| tinyglobby | 0.2.17 | MIT | build and tests only |
| to-regex-range | 5.0.1 | MIT | build and tests only |
| ts-interface-checker | 0.1.13 | Apache-2.0 | build and tests only |
| typescript | 5.9.3 | Apache-2.0 | build and tests only |
| typescript | 5.9.3 | Apache-2.0 | tests only |
| undici-types | 8.9.0 | MIT | tests only |
| update-browserslist-db | 1.4.0 | MIT | build and tests only |
| util-deprecate | 1.0.2 | MIT | build and tests only |
| vite | 6.4.6 | MIT | build and tests only |
| vitest | 5.1.2 | MIT | build and tests only |
| why-is-node-running | 3.2.1 | MIT | build and tests only |
| yallist | 3.1.1 | ISC | build and tests only |
