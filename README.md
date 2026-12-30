# Valence

**Local work, independently checked.**

Valence turns bounded requests into local, reviewable work: select the exact source, inspect the proposed scope, approve the read, and get a result with evidence you can check. It is designed for people who want dependable file and data workflows without sending their documents to a cloud service.

- **One conversation:** work with approved documents, CSV files and reviewed local jobs.
- **Evidence before action:** exact source scope, explicit approvals, independent checks and cited results.
- **Runs without a model:** the current public distribution uses deterministic CPU tools. No API key or GPU is required.

[Get started](#start-on-windows) · [Try a complete synthetic review](#try-a-synthetic-review) · [Privacy and files](#privacy-and-files)

Valence is a local-first work orchestration system. This source distribution retains the original Command Center interface and the foreground, source-bound review workflows from Build 26, along with the reviewed Goal, Capability, Reward, Coding and orchestration source modules required by that interface. It is a clean public distribution, not a copy of any operator's installation or private repository history.

## Start on Windows

Requirements: Python 3.14 with its standard library, SQLite FTS5 and Tkinter (included with the standard Windows installer). Use a nonsynchronized local fixed drive. No model weights, executable runtimes, browser extensions, account credentials or historical databases are distributed. The default app does not require an API key, Node.js, cloud service or GPU.

In PowerShell, from this distribution's root:

```powershell
python -B "Valence Shell Orchestrator/valence_v1/open_center.py"
```

Open the displayed `http://127.0.0.1:<port>/center` address in your own browser. The server binds loopback only. Close it with Ctrl+C. There is no automatic browser opening or remote listener. Windows file selection and verified working-copy publication are the supported native platform paths; other operating systems have not been qualified for those operations.

For first-run setup of an exact owned document or project folder, explicitly choose a folder and use an absolute path:

```powershell
python -B "Valence Shell Orchestrator/valence_v1/open_center.py" --workspace "C:\MyProjects\SampleProject" --name "Sample"
```

Replace the example path with a specific ordinary owned folder on your local fixed drive. Do not approve your home folder, drive root, system directory or credential storage. The setup registers metadata-selection scope only; selecting an item does not authorize reading or modifying it. Existing workspace mappings are not silently replaced. Later content reads require the existing exact plan and native consent controls.

## Try a synthetic review

Start with [First Review](examples/first-review/README.md), a fictional workshop manual and two small CSV files. The walkthrough shows how to select the exact input files, approve a read, and obtain independently checkable results: a cited inspection interval of **30 days** and an inventory total of **15.75**. No real documents, model, API key or source modification are needed.

![Illustrated walkthrough of a verified synthetic document lookup](https://github.com/Kyler-d06/Valence/releases/download/public-launch/Valence-verified-local-lookup.png)

[Watch the 54-second silent walkthrough (MP4)](https://github.com/Kyler-d06/Valence/releases/download/public-launch/Valence-54s-walkthrough.mp4). This illustration reflects an actual verified synthetic lookup tested with mocked native consent; it is not a live screen recording.

## What works in this distribution

- Original single-conversation Command Center with local distinct thread history, explicit workspace and metadata-only file/folder selection, member chips, revoke and exact source/version binding.
- Guided and typed selected-document review: literal and whole-word lookup, field transcription, version comparison with explicit governing source, and explicitly numbered SOP review. Results contain bounded source citations independently replayed from the supplied bytes. Unsupported or ambiguous requests are held or narrowed through visible choices.
- Guided and typed selected-record/CSV review: declared join keys/cardinality, filter, exact decimal aggregation and line citations. Plan and each selected member require separate read consent. The independent referee must agree.
- Bounded constants-only preview and a separately consented verified working copy, on Windows fixed local storage. Original files stay unchanged; no generated code is executed. A pending/uncertain publication or withdrawal is held for explicit reconciliation, not silently retried or deleted.
- Source-only deterministic scheduler contracts for supplied-number analysis, print-cost arithmetic, Markdown review report, matrix-state trace, workload allocation and reviewed table-step transitions. Native approvals, receipt verification and explicit Start remain separate from chat.
- Inert source-only adapter and static repository review code. Repository metadata review requires an exact approved local checkout and recognized metadata; no external clone/fetch or repository import/execution is part of this distribution. These paths require separate local qualification before any stronger capability statement.

The public source also preserves benign implementation modules for future review and qualification. They are **not** all registered, runnable public capabilities. In particular, local runtime admission, evidence-dependent experiments, archived research and teacher/team trials, automatic coding jobs, legacy dashboard actions, desktop control/capture and any network service integration are held, absent or withheld. There is no automatic capability promotion, arbitrary code execution or external provider dispatch.

## Local models

The local model architecture, resource guards, neutral advice contracts and pure synthetic policy comparison code are retained where reviewable. This source package contains no models, runtime binaries or private reference calibration. All model profiles report unavailable, and actual inference, GPU probing and runtime launch are held. Merely placing a checkpoint into an application folder is not admission; an independently reviewed runtime/checkpoint identity and matching public, resource-qualified evidence would be needed before a future release can enable it. No model or calibration is claimed supported by this package.

## Privacy and files

Do not add personal documents or installation state to the source tree you intend to publish. Local state is created under `var/`, excluded from source control. Use explicit owned input folders, and review the visible plan before approving reads. Source citations are displayed locally; selected content is not a new grant or external submission. The HTTP server exposes only the Command Center static assets and its bounded local command API. No arbitrary static directory is served. This is not a hardened multi-user service; keep binding on loopback and do not expose it over a proxy, port forward or public network.

## Verify the source-only package

```powershell
python -B tests/public_smoke.py
```

The tests create fresh synthetic temporary files and a disposable local ledger, mock native chooser/consent, exercise document/CSV verification and the supported Windows working-copy lifecycle. No actual model, external data, browser or target code execution is needed. The source manifest pins shipped files, not runtime state. The full original private development and evaluation corpus is deliberately not distributed.

## License

AGPL-3.0-only applies to eligible original Valence project code in this distribution. See `LICENSE` and `NOTICE.md`. Third-party software, model weights, runtime executables, external research snapshots and private datasets are not bundled or relicensed. Optional external dependencies retain their own licenses.