# Release dependency and source notices

The core wheel uses the Python standard library and declares zero third-party runtime requirements. It contains the project's Python code, JSON schemas, Altium script project and provenance, license and notices. The optional SDK, tests and build tools are installed separately. The sdist also carries synthetic fixtures, the Skill, tests, operator scripts and documentation.

## Resolved Python distributions

The table records installed distribution metadata in the release environment. `mcp-sdk` includes the transitive closure of the optional SDK, including the cryptography extra requested by PyJWT. The `test` and `build` columns identify development use. License expressions come from distribution metadata or the distribution's license files. Retain each dependency's own licenses and notices when transferring its wheels. Regenerate the table and the machine-readable inventory with `python scripts/dependency_inventory.py`. [Direct requirements and observed versions](config/dependency-inventory.json)

<!-- inventory -->

| Distribution | Observed version | License | Used by |
|---|---|---|---|
| annotated-types | 0.8.0 | MIT | mcp-sdk |
| anyio | 4.16.0 | MIT | mcp-sdk |
| attrs | 25.3.0 | MIT | test, mcp-sdk |
| cffi | 2.1.1 | MIT-0 | mcp-sdk |
| click | 8.5.1 | BSD-3-Clause | mcp-sdk |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause | mcp-sdk |
| h11 | 0.16.0 | MIT | mcp-sdk |
| httpcore2 | 2.18.1 | BSD-3-Clause | mcp-sdk |
| httpx2 | 2.18.1 | BSD-3-Clause | mcp-sdk |
| idna | 3.22 | BSD-3-Clause | mcp-sdk |
| iniconfig | 2.1.0 | MIT | test |
| jsonschema | 4.26.0 | MIT | test, mcp-sdk |
| jsonschema-specifications | 2025.9.1 | MIT | test, mcp-sdk |
| mcp | 2.3.0 | MIT | mcp-sdk |
| mcp-types | 2.3.0 | MIT | mcp-sdk |
| opentelemetry-api | 1.46.1 | Apache-2.0 | mcp-sdk |
| packaging | 25.0 | Apache-2.0 OR BSD-2-Clause | test |
| pluggy | 1.6.0 | MIT | test |
| pycparser | 3.12 | BSD-3-Clause | mcp-sdk |
| pydantic | 2.14.4 | MIT | mcp-sdk |
| pydantic-core | 2.50.5 | MIT | mcp-sdk |
| pygments | 2.19.2 | BSD-2-Clause | test |
| pyjwt | 2.15.1 | MIT | mcp-sdk |
| pytest | 8.4.1 | MIT | test |
| python-multipart | 0.0.34 | Apache-2.0 | mcp-sdk |
| referencing | 0.37.0 | MIT | test, mcp-sdk |
| rpds-py | 2026.9.1 | MIT | test, mcp-sdk |
| setuptools | 78.1.1 | MIT | build |
| sse-starlette | 3.7.1 | BSD-3-Clause | mcp-sdk |
| starlette | 1.10.0 | BSD-3-Clause | mcp-sdk |
| truststore | 0.10.5 | MIT | mcp-sdk |
| typing-extensions | 4.16.0 | PSF-2.0 | test, mcp-sdk |
| typing-inspection | 0.4.5 | MIT | mcp-sdk |
| uvicorn | 0.56.0 | BSD-3-Clause | mcp-sdk |
| wheel | 0.45.1 | MIT | build |

<!-- end inventory -->

Windows adds pywin32 (SDK) and colorama (Click and pytest). They have Windows wheelhouse constraints, with pywin32 build 311 carrying the PSF license and Colorama 0.4.6 carrying the BSD license. Their packages are outside the Linux installed inventory. [pywin32 release](https://pypi.org/project/pywin32/311/) · [Colorama release](https://pypi.org/project/colorama/0.4.6/)

## Altium bridge and design provenance

The Python file transport and selected DelphiScript routines derive from George Saliba’s Apache-2.0 project salitronic/eda-agent at ba0a11494a9f870b0640615fe6f0758451e41467. Source headers retain George Saliba and Vincent Himpe’s attributions. The release includes the upstream license and NOTICE and identifies the modified files in its provenance. [License](altium_scripts/LICENSE) · [NOTICE](altium_scripts/NOTICE) · [Bridge provenance](config/bridge-provenance.json)

The routing kernel and graph helpers are independent Python implementations. PCBRouteAgent and PCBWorld informed the planning and feedback workflow. The rule-tracing and CLI references are described in the implementation plan. No PCBWorld Engine, KiCad engine, pretrained weights or customer designs are included. All shipped board inputs are synthetic JSON fixtures. [Design references](docs/IMPLEMENTATION_PLAN.md) · [Fixture provenance](fixtures/README.md)
