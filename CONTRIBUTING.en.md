# Contributing

English | [简体中文](CONTRIBUTING.md)

Thank you for helping to improve InkCraft. Please read this guide before you open an Issue or a pull request.

## Questions and feedback

- **Bugs**: look at [Troubleshooting](docs/en/troubleshooting.md) first. If that does not solve it, follow [Reporting a problem](docs/en/troubleshooting.md#6-reporting-a-problem), which covers the steps, what to attach for each kind of problem, and privacy.
- **Feature suggestions**: describe the situation and the result you want, ideally with a sketch or a sample document.
- **Security problems**: do not report them in public. Report them privately as described in the [Security policy](SECURITY.en.md).

## Ways to contribute

You can help without writing code:

- **Testing on real machines and Windows**: machine control, the Windows scripts and scan recognition still need to be verified on real devices. The open items are listed in [Not yet verified, and known limitations](docs/en/architecture.md#11-not-yet-verified-and-known-limitations).
  Open an Issue with your device, the steps and the result; reports that something works are just as useful. Before you test on a real machine, read [Connecting and controlling the machine](docs/en/machine_control.md).
- **Adding to Issues**: say whether you can reproduce an existing Issue, or give simpler steps to reproduce it.
- **Documentation**: correct mistakes, add explanations or improve the English translation; see [Changing the documentation](#changing-the-documentation).
- **Code**: you can open a pull request for a bug fix directly. For new features, larger refactoring, or changes to file formats or the API, open an Issue first to agree on the approach, so that your work does not end up impossible to merge.

## Development setup

Install the dependencies as described in [Installation and startup](docs/en/getting_started.md#2-installation). `uv sync` already includes the packages needed for testing. If you install with `pip`, also run:

```bash
pip install pytest pytest-asyncio httpx
```

During development, start the backend and frontend separately; both reload when the code changes. Start the backend in one terminal:

```bash
uv run uvicorn inkcraft.api.app:create_app --factory --reload --host 127.0.0.1 --port 8765
```

Start the frontend in another terminal, then open the address it prints. `/api` and `/ws` are forwarded to port 8765:

```bash
npm --prefix frontend run dev
```

You do not need a real machine: choose 「仿真机」 (Simulator) in the serial port list of the 「写字机」 (Machine) panel.

### Directory layout

| Directory | Contents |
| --- | --- |
| `backend/inkcraft/` | FastAPI backend |
| `frontend/` | React 18 + TypeScript + Vite workbench |
| `packages/hwfont_sdk/` | Reading, writing and verifying `.hwfont` files; shared by the backend and font building |
| `colab_builder/` | Handwriting font building: `hwbuilder/` holds the pipeline and command line, `notebooks/` the Colab notebooks |
| `config/` | Built-in machine profiles and the MinerU configuration template |
| `fonts/` | Built-in demo fonts |
| `scripts/` | OpenAPI export, demo font generation, MinerU video memory benchmark, Windows packaging, pushing to the website |
| `windows/` | Windows install and start scripts |
| `docs/` | Documentation; the English version is in `docs/en/` |
| `tests/` | Unit tests, snapshot regression tests and simulator integration tests |

The [Feature map](docs/en/FEATURES.md) describes what each module does, and [Architecture](docs/en/architecture.md) the design conventions.

## Checks before submitting

Backend tests:

```bash
uv run pytest
```

The API definition matches the code:

```bash
uv run python scripts/export_openapi.py --check
```

Frontend types, tests and build, run in the `frontend/` directory:

```bash
npm run gen:api:check && npm run typecheck && npm test && npm run test:node && npm run build
```

The tests use the simulator and synthetic samples. They need no machine, GPU or built frontend. 5 tests that depend on local sample PDFs are skipped automatically. Without the optional `ocr` component, 3 more are skipped.
`npm test` runs the tests under `src/` with Vitest. `npm run test:node` runs the tests under `tests/` with Node's own test runner and needs Node 22.18 or later; CI does not run it at present.

GitHub Actions runs the checks above on every pull request (Python 3.11 and 3.13).

- When you change API models or routes, run `uv run python scripts/export_openapi.py` to update `docs/openapi.json`, then `npm run gen:api` in `frontend/` to regenerate `src/api/schema.d.ts` (do not edit it by hand).
- A new route that returns JSON needs a response model in `backend/inkcraft/api/responses.py`, listed in the route's `responses=`. The tests check that actual responses match the model. WebSocket messages are not part of OpenAPI; their types are still maintained by hand in `frontend/src/api/domain/machine.ts`.
- After changing the built-in glyphs, run `uv run python scripts/generate_demo_writers.py` to regenerate the demo fonts.
- When you change formula layout, chart drawing or the demo fonts on purpose, run `INKCRAFT_UPDATE_GOLDEN=1 uv run pytest tests/unit/test_formula_golden.py tests/unit/test_chart_golden.py` to update the snapshots, then open `tests/golden/formulas.svg` and `charts.svg` in a browser and look them over.
- `tests/golden/horizontal_layouts.json` records horizontal layouts, to confirm that a change does not affect them. Do not update it unless you mean to change horizontal layout.
- Include tests with new features and bug fixes. Cover changes to GRBL behavior on `MockGrblTransport`.
- For changes that affect real movement (coordinate mapping, raising and lowering the pen, emergency stop, resuming), state in the description which machine you tested them on.

### Changing the documentation

When a change is visible to users, update the relevant document and the 「未发布」 (Unreleased) section of `CHANGELOG.md` in the same pull request. The Chinese and English versions must be changed together; the changelog is in Chinese only. For style and terms, follow the [Chinese documentation rules](docs/README.md#文档规范) and the [English glossary](docs/en/README.md#glossary).
`tests/unit/test_docs.py` checks links, heading levels, code blocks and the index, and that the two versions have the same structure. If you cannot write Chinese, say so in the pull request, and the maintainer will add the Chinese version.

## Releasing

1. Replace the built-in list of download lines with the latest one from the website using the command below (if it cannot be fetched, the old one is kept), update the version number (`backend/inkcraft/__init__.py`, `backend/pyproject.toml`, `frontend/package.json`) and `CHANGELOG.md`, run `uv lock` and `npm --prefix frontend install --package-lock-only` to update the two lock files, export OpenAPI again, and merge to `main`.
2. Publish a Release on GitHub with the tag `v<version>` and put the release notes in its body. Users see this text before updating; after updating they see the section for that version in `CHANGELOG.md`. Use 「### 新增」 (Added), 「### 变更」 (Changed), 「### 修复」 (Fixed) and 「### 安全」 (Security) as subheadings; the update window uses them to group and count the changes.
3. The 「发布安装包」 (Publish package) workflow then builds `inkcraft-windows-portable.zip` and uploads it to the Release. Without this file, installed copies can only announce the new version and cannot update automatically.
4. Stable versions are then pushed to the project website as `inkcraft-<version>-windows-portable.zip`. If this step fails, the release is not affected: run the 「补推官网」 (Push to website again) workflow by hand in Actions and enter the tag. Do the same after turning a pre-release into a stable version.

```bash
uv run python backend/inkcraft/update/lines.py --from https://www.muyangplus.top/dl/lines.json backend/inkcraft/update/lines.json
```

Pushing to the website needs three repository secrets: `DOWNLOADS_URL` (address of the admin API, without a trailing `/`), `DOWNLOADS_TOKEN` (push token) and `DOWNLOADS_SIGNING_KEY` (private signing key). Do not write the API address in code, workflows or pull requests.
Once a version is on the website, do not replace the package in its Release: the website never replaces a file under the same version number, and if the two differ, InkCraft discards the package from the website and downloads it from GitHub.

Versions marked as pre-release are offered only to users who chose 「包括预发布版」 (Include pre-releases) in the settings.
`启动墨迹工坊.bat` is running during an update, so it is never updated itself. Put startup logic in `windows/start_windows.ps1`.

## Code conventions

- Python ≥ 3.11 with complete type annotations. The module layers are `api → core / layout / gcode / grbl / machine → hwfont_sdk`; lower layers must not import `inkcraft.api.app`.
- Layout and preview always use **page coordinates** (mm, origin at the top left, y down). Conversion to machine coordinates happens only in `inkcraft.machine.geometry`.
- Text shown to users is in Simplified Chinese; code comments and identifiers are in English.
- Do not commit third-party commercial software or its license files, scans of personal handwriting, training output, `data/`, `dist/` or `.env`.

## Commit messages and pull requests

1. Fork this repository and create a branch from the latest `main`. Start its name with `fix/` or `feat/`, for example `fix/table-missing-glyph`.
2. Make your change, include tests, and update the documentation and changelog with it.
3. Run the [checks before submitting](#checks-before-submitting) and push to your fork.
4. Open a pull request against `main` and fill in the template. If it is not finished yet, mark it as a draft.
5. If the automatic checks fail, read the log and push further commits to the same branch. Do the same when you respond to review comments; there is no need for a new pull request.

Please follow these conventions:

- Each commit does one thing. Its message briefly says, in Chinese, what was done and why, for example `修复：步进Z轴抬笔方向判断` (Fix: how the pen-up direction of the stepper Z axis is determined).
- Signing commits with SSH or GPG is recommended (`git commit -S`).
- Each pull request solves one problem, without unrelated reformatting or refactoring.
- A pull request description contains a summary of the change, how it was tested, screenshots (for interface changes) and related Issues (write `Fixes #number` to close the Issue automatically on merge). It may be in English.
- You may use AI tools, but read, understand and test every change yourself before submitting, and say which parts you have not tested.
- By submitting, you agree to license your contribution under the [Apache License 2.0](LICENSE).
