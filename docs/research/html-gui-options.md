# Architectural Investigation: HTML-Based GUI Replacement for MxDC (Built on `xstyra`)

**Date:** 2026-12-18  
**Scope:** Research and architectural evaluation (no implementation) of HTML-based GUI options to replace the GTK3 user interface in `mxdc`, accounting for the ongoing extraction of `mxdc`'s non-GUI core into [`../xstyra`](file:///home/michel/Projects/xstyra).  
**Baselines:**
- `mxdc` (`dev-refresh`): ~31.4k LOC Python (~11k LOC GTK3 UI in `controllers/`, `widgets/`, `utils/gui.py` + 31.6k LOC Glade `.ui` XML).
- `xstyra` (`main`, ADRs 0001–0013): Clean headless `Beamline`/`Device`/`Engine`/`Service` core + `xstyra.server` (`szrpc` RPC & `XPUB`/`XSUB` signal broadcast), Python 3.15, PyGObject ≥3.54.5, `pyepics`, `mxio`, `redis`, `szrpc`.

---

## 1. Executive Summary & Recommendations

Inspecting [`../xstyra`](file:///home/michel/Projects/xstyra) substantially simplifies and de-risks an HTML GUI replacement for `mxdc`. **`xstyra` has already eliminated the hardest legacy coupling from `mxdc`'s core**:
- **Zero `Gtk`, `WebKit2`, `Twisted`, `gepics`, or `zope.interface`** remain in `xstyra/src/`.
- The GTK `LoginForm` leak (`mxdc/services/clients.py:29`) and `ISampleStore` controller leak (`mxdc/engines/centering.py:113`) are gone; EPICS CA is wrapped directly on `xstyra.core.Object` (`xstyra/comm/ca.py`).
- **`xstyra.server` (`EngineServer` / `EngineService`) already exists** (ADRs [0009](file:///home/michel/Projects/xstyra/docs/adr/0009-szrpc-remote-engine-server.md), [0010](file:///home/michel/Projects/xstyra/docs/adr/0010-szrpc-signal-broadcast-proxy.md), [0011](file:///home/michel/Projects/xstyra/docs/adr/0011-remote-engine-discovery-and-resolution.md)): a single-process headless `szrpc` server owning one `Beamline` and `beamline.lock`, running a daemon `GLib.MainLoop` thread automatically, exposing out-of-band `@control` RPCs (`stop`, `pause`, `resume`, `status`), hooking client disconnect/cancel to `engine.stop()`, and broadcasting `Engine.Signals` over `XPUB`/`XSUB`.
- **Sample alignment and optics are already web-friendly:** [ADR-0012](file:///home/michel/Projects/xstyra/docs/adr/0012-alignment-locator-and-schemes.md) makes `ManualAlignment` stateless per click (never holding `beamline.lock` while waiting for human input), and [ADR-0013](file:///home/michel/Projects/xstyra/docs/adr/0013-microscope-device-group.md) consolidates camera, zoom, pixel scale, beam center, focus, and illumination into one `Microscope` `Device Group`.

**Consequently, the HTML GUI should be built directly on top of `xstyra`**, separated by a thin **Web Gateway + Media Bridge** that fills the four concrete gaps between `xstyra.server` today and a full interactive browser client:
1. **Live `Device` telemetry fan-out** (`EngineService` currently broadcasts only `Engine.Signals` and offers pull-only `inspect_device`).
2. **Interactive `Device` / `Mode` / `Tuner` actions** (reconciling [ADR-0009](file:///home/michel/Projects/xstyra/docs/adr/0009-szrpc-remote-engine-server.md)'s deliberate exclusion of direct device-mutation RPCs with interactive UI controls via thin `Engine`s or lock-aware control endpoints).
3. **Out-of-band binary media streaming** (`Camera` video frames and `Detector` `mxio`/ZeroMQ diffraction frames bypass msgpack `EngineService`).
4. **Remaining `mxdc` application-layer workflows** not yet ported to `xstyra` (`Automator`, `SampleStore`, `Chat` implementation, `MAD`/`chooch` workflow, `Analysis` report indexing, `DataForm` coupled physics, `Dewar` geometry, and user auth / single-operator seat locking).

Building the web UI against `xstyra` also unifies `mxdc`, `hutchviewer`, and `imgview` into role-based routes of one web app, eliminates remote-desktop (NoMachine/VNC) access, and turns `WebKit2` HTML processing reports (`auto.html`) into native browser views.

### Top Candidate Proposals (Ranked)

| Rank | Candidate Architecture | Core Stack (on top of `xstyra`) | Best Fit When... |
|---|---|---|---|
| **1** | **Decoupled FastAPI Web Gateway + Modern TypeScript SPA** *(Recommended Overall)* | `xstyra-server` (`szrpc`) → FastAPI/Uvicorn Web Gateway → **React 19 + TypeScript + Vite** + `@h5web/lib` (WebGL2) + Konva/Canvas2D + uPlot/ECharts *(alt: Vue 3 or Svelte 5)* | Best long-term ceiling, native 60fps Canvas/WebGL for `Microscope` overlays & `Detector` frames, direct reuse of synchrotron `@h5web/lib`, aligns with MXCuBE-Web / Daiquiri / Diamond. Requires TypeScript/frontend investment. |
| **2** | **NiceGUI + Targeted Custom Vue/Canvas Components** *(Recommended for Python-Only Team)* | `xstyra-server` (or in-process `xstyra`) → NiceGUI (FastAPI + Vue 3/Quasar + Socket.IO) + 2 custom `.js`/`.vue` Canvas/WebGL components (`MicroscopeCanvas`, `DiffractionViewer`) | Maintained by a small beamline-scientist Python team without dedicated frontend engineers. ~85–90% pure Python, zero mandatory npm build, direct FastAPI routes for MJPEG/tiles/abort. |
| **3** | **Reflex (Python → React/Next.js)** | `xstyra-server` → Reflex (`rx.State` / `rx.SharedState` + FastAPI) + wrapped React components (`rx.Component` for `@h5web/lib`, Canvas, Plotly) | Team wants Python authoring while retaining access to React's `@h5web/lib`, willing to accept Node/Next.js build complexity and framework coupling. |
| **4** | **FastAPI + HTMX / SSE + Targeted JS Islands** | `xstyra-server` → FastAPI + Jinja2/FastHTML + HTMX (SSE/WS) + 3 standalone Canvas/WebGL/Plot JS islands | Strongly prefer minimal frontend build tooling and server-rendered HTML for forms/tables/status, isolating complex graphics into 3 small JS modules. |

**Orthogonal Packaging Lens:** Pure **Browser / PWA** (`chromium --app=...` on control-room monitors) should be the primary delivery model. Wrapping Candidate 1 or 2 inside `pywebview`, Tauri, or Electron is an optional local packaging choice—not an architectural substitute for `xstyra` + Web Gateway.

### Summary Comparison Matrix

| Criterion | 1. FastAPI + TS SPA (React) | 2. NiceGUI + Custom Vue | 3. Reflex (Python→React) | 4. FastAPI + HTMX + Islands |
|---|---|---|---|---|
| **`Microscope` Video + 6-Layer Overlays** | **Excellent** (native Canvas/Konva, 60fps pointer capture) | **Good** (requires custom `.vue`/`.js` component) | **Good** (requires wrapped React canvas component) | **Good** (standalone JS Canvas island) |
| **Diffraction Viewer (4k×4k @ 10 Hz)** | **Excellent** (native `@h5web/lib` WebGL2 or custom shader) | **Good** (custom WebGL/Canvas Vue component + tile API) | **Good–Very Good** (can wrap `@h5web/lib` via `rx.Component`) | **Good** (standalone WebGL2/Canvas island) |
| **10 Hz Telemetry, Safety & Hold-to-Jog** | **Excellent** (explicit WS channels, zero head-of-line blocking) | **Good** (Socket.IO + dedicated FastAPI stop/watchdog routes) | **Fair–Good** (state-diff WS overhead on rapid events; needs care) | **Fair–Good** (SSE for telemetry + explicit JS for hold-to-jog) |
| **Clean Fit with `xstyra-server` (`szrpc`)** | **Excellent** (pure-`asyncio` gateway, zero GLib in web tier) | **Excellent** (FastAPI underneath, clean `szrpc` or direct client) | **Good** (FastAPI underneath, extra state serialization layer) | **Good** (pure-`asyncio` gateway, server templates) |
| **Python-Only Team Maintainability** | **Moderate** (dual-language Python + TS/React repo) | **High** (~85–90% Python, small Vue surface) | **Medium–High** (Python UI, debugs React/Next.js compilation) | **Medium–High** (Python + HTML templates + ~3 JS islands) |
| **Multi-Client & Control-Seat Arbitration** | **Excellent** (explicit backend state & RBAC) | **Good** (`Client.instances` + shared backend state) | **Good** (`rx.SharedState` + token linking) | **Good** (server-authoritative HTML + SSE fan-out) |
| **Synchrotron Ecosystem Alignment** | **Highest** (MXCuBE-Web, ESRF Daiquiri/H5Web, DLS Daedalus) | **Moderate** (strong in robotics/IoT/lab control) | **Low–Moderate** (data apps, rare at beamlines) | **Low–Moderate** (standard web, no synchrotron libs) |
| **Long-Term Framework Risk** | **Very Low** (standard HTTP/WS API + swappable frontend) | **Low–Moderate** (tied to NiceGUI/Quasar conventions) | **Moderate** (compiler/runtime lock-in, rapid API churn) | **Low** (web standards + thin HTMX layer) |

---

## 2. `xstyra` + `mxdc` Architectural Baseline & Integration Gaps

### 2.1 What `xstyra` Already Provides

Reviewing [`../xstyra`](file:///home/michel/Projects/xstyra) shows that the core extraction is well advanced and already follows disciplined domain boundaries ([`GLOSSARY.md`](file:///home/michel/Projects/xstyra/GLOSSARY.md), ADRs 0001–0013):

| Capability | Status in `xstyra` | Primary Source |
|---|---|---|
| **Reactive `Object` / `Device` / `DeviceGroup` / `Beamline`** | Ported, zero GTK/Twisted/Zope; dotted `Device Path` resolution, extensible health bitmask (`ADR-0006`). | [`core/objects.py`](file:///home/michel/Projects/xstyra/src/xstyra/core/objects.py), [`ADR-0001`](file:///home/michel/Projects/xstyra/docs/adr/0001-consolidated-device-group.md), [`ADR-0003`](file:///home/michel/Projects/xstyra/docs/adr/0003-gobject-reactive-core.md), [`ADR-0008`](file:///home/michel/Projects/xstyra/docs/adr/0008-hierarchical-device-labeling.md) |
| **EPICS CA (`PV`)** | Direct `pyepics` wrapper on `xstyra.core.Object` (`gepics` removed). | [`comm/ca.py`](file:///home/michel/Projects/xstyra/src/xstyra/comm/ca.py) |
| **`MXBeamline` Hardware Suite** | `mode`, `energy`, `tuner`, `distance`, `two_theta`, `beam`, `goniometer`, `microscope`, `detector` (`dectris`/`rayonix`/`adsc`/`sim` + `FileMonitor`/`StreamMonitor`), `mounter` (`isara`/`sam`/`sim`), `mca`, `cryostat`, `hygrostat`, `facility`, `beamstop`, `shutters`, `hutches`, `i0..i3`, `video` (`redis`/`mjpeg`/`axis`/`sim`). | [`beamlines/mx.py`](file:///home/michel/Projects/xstyra/src/xstyra/beamlines/mx.py), [`ADR-0013`](file:///home/michel/Projects/xstyra/docs/adr/0013-microscope-device-group.md) |
| **Experiment `Engine`s** | `MXCollector`/`Run` (`diffraction`), `StepScan`/`FlyScan`/`MeshScan`/`GridSettings`/`Recorder` (`scanning`), `XRF`/`XANES` (`spectroscopy`), `ManualAlignment`/`AutoAlignment`/`DiffractionAlignment` (`alignment`). | [`engines/`](file:///home/michel/Projects/xstyra/src/xstyra/engines), [`ADR-0012`](file:///home/michel/Projects/xstyra/docs/adr/0012-alignment-locator-and-schemes.md) |
| **External `Service`s** | `MxLIVE` (Bearer API key, no GTK dialog), `DPService` (`analysis`), `DSService` (`storage` over `szrpc`), `Chat` base class, `console`. | [`services/`](file:///home/michel/Projects/xstyra/src/xstyra/services) |
| **Remote `EngineServer` (`xstyra-server`)** | Single-process threaded `szrpc.Server` (`instances=1`), `beamline.lock` fail-fast (`BeamlineBusyError`), daemon `GLib.MainLoop` thread, `@control` out-of-band `stop`/`pause`/`resume`/`status`, `request.on_cancel(engine.stop)`, `XPUB`/`XSUB` broadcast of `engine.<name>.<signal>`, auto-discovery + `Device Path` coercion. | [`server/server.py`](file:///home/michel/Projects/xstyra/src/xstyra/server/server.py), [`ADR-0009`](file:///home/michel/Projects/xstyra/docs/adr/0009-szrpc-remote-engine-server.md), [`ADR-0010`](file:///home/michel/Projects/xstyra/docs/adr/0010-szrpc-signal-broadcast-proxy.md), [`ADR-0011`](file:///home/michel/Projects/xstyra/docs/adr/0011-remote-engine-discovery-and-resolution.md) |

### 2.2 Remaining `mxdc` Scope & Four Web-Gateway Gaps to Close

**Still in `mxdc` (not yet in `xstyra`):**
- **GTK3 UI layer to replace:** `mxdc/controllers/` (20 files, 5,701 LOC), `mxdc/widgets/` (15 files, 4,386 LOC), `mxdc/utils/gui.py` (937 LOC), 31 Glade `.ui` files (`mxdc_main.ui`, `mxdc_hutch.ui`, `scanplot.ui`, dialogs/forms), `styles.css`, `mxdc.gschema.xml`.
- **Entrypoints to unify:** `mxdc` (`mxdcapp.py`), `hutchviewer` (`hutchapp.py`, staff-only), and `imgview` (`imageapp.py`) collapse into routes (`/`, `/hutch`, `/viewer`) of one web UI; `blconsole` (`xstyra-console`/`xstyra-server-console`) stays CLI/Jupyter (optionally pushing scan plots to `/scans/live`); `plotxdi` and `archiver` stay standalone CLI utilities.
- **Application-level orchestration still in `mxdc`:** `Automator` (7-step pipeline), `SampleStore` (MxLIVE sample list, group filtering, transfer orchestration), concrete Redis `Chat` (`Messenger`, base class stubbed in `xstyra/services/base.py:94`), `MAD`/`chooch` processing workflow, `Analysis` report tree/indexing, `DataForm` coupled physics validation (`widgets/datawidget.py`), `Dewar` normalized port geometry (`utils/automounter.py`), and user/session preferences.

**Four concrete gaps between `xstyra.server` today and a browser GUI:**
1. **Push `Device` Telemetry Missing:** `EngineService` only publishes `engine.<name>.<signal>` (`server.py:21,223-244`) and exposes pull-only `inspect_device(path)`. A browser cockpit needs 5–10 Hz coalesced push updates for `I0`, `I1`, `facility` ring current, `goniometer.omega`, `energy`, `beam` (aperture/transmission/flux), `cryostat`, `hygrostat`, `shutters`, `hutches`, `mounter`, `mode`, `microscope` (`zoom`/`scale`/`beam_center`), and `Device` `health` bitmasks + `busy`/`active` states.
2. **Direct Interactive Controls vs. ADR-0009:** [ADR-0009](file:///home/michel/Projects/xstyra/docs/adr/0009-szrpc-remote-engine-server.md) intentionally excludes direct remote `Device` mutation RPCs so safety checks and mode transitions stay encapsulated inside `Engine`s. Interactive `mxdc` controls (`Setup` `Positioner` moves, `ModeSwitcher`, `ShutterGroup` toggles, `Beam` transmission/aperture, `Microscope` zoom/lighting/`omega` step, `Tuner` hold-to-jog, `PTZCamera` pan/zoom/presets, `Cryostat` anneal, `Hygrostat` RH/T) must therefore be exposed either as:
   - **Thin `Engine`s** registered on `EngineServer` (e.g., `MovePositioner`, `SwitchMode`, `SetBeam`, `SetLighting`, `ControlShutter`, `StepTuner`, `AnnealCryostat`) — cleanly honoring ADR-0009 and `beamline.lock`! *(Note: non-exclusive UI-only actions like `PTZCamera` pan/zoom or `Microscope` lighting may want a separate lock policy so operators can adjust lights or hutch cameras during a long scan.)*
   - Or lock-aware gateway endpoints if co-hosted in-process.
3. **Out-of-Band Binary Media Streams:** `EngineService` lossily coerces non-msgpack signal payloads via `describe()` / `str()` ([ADR-0010](file:///home/michel/Projects/xstyra/docs/adr/0010-szrpc-signal-broadcast-proxy.md)). `Camera` PIL `Image` frames (`xstyra/devices/video/base.py:98`) and `Detector` `mxio` dataset frames (`xstyra/devices/detector/monitor.py:68`) must never traverse `szrpc` msgpack broadcasts; they require dedicated HTTP/WebSocket/WebRTC media endpoints (explicitly anticipated by [ADR-0012](file:///home/michel/Projects/xstyra/docs/adr/0012-alignment-locator-and-schemes.md): *"the UI streams `Camera` video independently"*).
4. **Reconnect & State Resync (`ADR-0010` caveat):** `EngineClient` does not auto-reconnect/resubscribe after network drops. The web gateway must wrap `szrpc` with automatic reconnect, resubscribe, and full state snapshot hydration (`status()` + `list_devices()` / `inspect_device()`), and push a clear stale/disconnected banner to browsers whenever the link drops.

### 2.3 Backend Integration Topology: Two-Process Gateway vs. Single-Process Co-Host

Because `xstyra` removed `Twisted` and already runs a daemon `GLib.MainLoop` thread inside `EngineService.on_start()` ([`server.py:167-177`](file:///home/michel/Projects/xstyra/src/xstyra/server/server.py#L167-L177)), bridging `xstyra` to an ASGI web framework (FastAPI/Uvicorn) is much cleaner than it was in legacy `mxdc`:

| Topology | How It Runs | Pros | Cons |
|---|---|---|---|
| **Topology A: Two-Process (`xstyra-server` + Pure-`asyncio` Web Gateway)** *(Recommended for Production)* | `xstyra-server` owns `Beamline`, `GLib.MainLoop`, EPICS PVs, `beamline.lock`. Separate FastAPI/Uvicorn process talks to `xstyra-server` via `szrpc` (`port` / `port + 2`), plus a Media Bridge reading Redis/Axis cameras & Eiger ZMQ/disk. | **Zero GLib in web process** (Uvicorn/`uvloop` runs natively); web restarts/deploys never interrupt active data collection; matches ADR-0009/0010/0011; CLI (`xstyra-server-console`) and web UI share one `EngineServer`. | Requires extending `xstyra.server` with throttled `device.<path>.*` XPUB broadcasts + thin interactive control `Engine`s (and handling `szrpc` reconnect). |
| **Topology B: Single-Process Co-Host (`xstyra` `Beamline` + Uvicorn Daemon Thread)** *(Fastest Phase-1 Prototype)* | Main process owns `Beamline` + `GLib.MainLoop`; `uvicorn.Server` (with `install_signal_handlers` overridden) runs in a background daemon thread; signals cross via `loop.call_soon_threadsafe`. | Instant direct access to live `Device` signals, `Camera.frame` PIL images, and `Detector` `mxio` arrays without extending `szrpc` first. | Web crashes/restarts take down the `Beamline` process; blurs separation between hardware daemon and web tier. |
| **Not Recommended: `GLibEventLoopPolicy` inside Uvicorn** | Forces Uvicorn onto PyGObject's experimental `gi.events.GLibEventLoopPolicy`. | Single thread in theory. | Conflicts with `uvloop`/Uvicorn lifecycle & thread-bound `MainContext` (`RuntimeError`); unnecessary given `xstyra`'s existing daemon `GLib.MainLoop` and `szrpc` boundary. |

### 2.4 Six Hard UI & Domain Requirements (Unchanged by `xstyra`)

1. **Diffraction Image Viewer (`mxdc/widgets/imagewidget.py` + `xstyra/devices/detector/monitor.py`) — Hardest Widget:**
   - Arbitrary detector bit depths up to 4k×4k 16/32-bit (32–64 MB raw) via `mxio` + live Eiger ZeroMQ `StreamMonitor` (≤10 Hz) / `FileMonitor` (≤5 Hz).
   - Auto-contrast `(1, 99.85)` percentiles on upper-left quadrant, scroll-wheel contrast multiplier (`0.1x–10x`), `binary`/`inferno` LUTs, left-drag box zoom + undo stack, middle-drag pan, dynamic resolution rings every 30 mm (with Å labels), XDS spot overlays (`frame ± 1`), live hover `(X, Y, raw I, d Å)`, right-drag 5×5 Bresenham radial line-profile inset.
2. **Live `Microscope` & Hutch `Camera` Video + 6-Layer Vector Overlays (`mxdc/widgets/video.py`, `controllers/microscope.py`, `xstyra/devices/microscope.py`):**
   - Cameras (`REDISCamera` 1280×1024 @ 15 fps, `MJPGCamera`/`MJPGStream` @ 10–20 fps, `AxisPTZCamera` 1920×1080 @ 10 fps + VAPIX CGI) are all JPEG/MJPEG — **no RTSP or GStreamer**.
   - 6 interactive vector overlays rendered at 60 fps in browser Canvas/SVG: beam crosshair & aperture circle (`beam.aperture` + `microscope.get_mm_per_pixel()`), middle-drag µm ruler, drag-to-draw raster box, ML loop/crystal/pin annotations (2 s TTL), live 3D-reprojected saved points (`GonioStage.xyz_to_screen` — fixed in ADR-0012!), and 2D `Mesh Scan` grid + live score heatmap, plus false-color toggle, click-to-center (`ManualAlignment`), and `Ctrl+Scroll` ±10° omega.
3. **Real-Time Telemetry, Hold-to-Jog & Safety Interlocks:**
   - Coalesced 5–10 Hz telemetry updates with immediate push for discrete `busy`/`active`/`health`/interlock transitions.
   - `Tuner` hold-to-jog (100 ms repeat on press) requires a server-side **dead-man watchdog (~250 ms)** + `pointercancel`/`blur` handlers so dropped network packets cannot cause runaway tuning.
   - Dedicated non-blocking stop/abort route mapping directly to `xstyra.server`'s `@control` `stop` RPC (never queued behind media streams) + server-enforced mode/busy interlocks.
4. **Coupled Acquisition Physics & Queue State:**
   - `DataForm` coupled validation (energy ↔ distance ↔ resolution, delta ↔ exposure rate, inverse-beam caps, frame counts, overwrite checks) and `GridSettings` (`xstyra/engines/scanning/grids.py`) must execute/validate authoritatively in Python.
5. **Scientific Plots & Scrolling Strip Charts (`widgets/plotter.py`, `ticker.py`, `controllers/scans.py`):**
   - Multi-Y stacked axes, live streaming `StepScan`/`FlyScan` curves, 2D snake-scan `MeshScan` heatmaps, crosshair hover across all axes, `XANES`/MAD f'/f" overlays, `XRF` peak decomposition + toggleable element sticks, and 240 ms / 500 ms scrolling strip charts (`Tuner`, `Hygrostat`).
6. **Auth, Single-Operator Control Seat & Server-Side Filesystem:**
   - Replace Unix UID (`pwd.getpwuid`) and mDNS single-instance collision with MxLIVE JWT/OIDC login, a **single active operator token** (with staff override and unlimited read-only observers), a scoped server-side file browser modal replacing `Gtk.FileChooserDialog`, removal of `os.chdir()` and `gnome-terminal`, and native HTTP `<iframe>` + SSE log tail replacing `WebKit2` + `auto.html`.

---

## 3. Synchrotron Beamline Precedents

Peer synchrotron MX facilities that migrated off desktop toolkits converged on the exact same decoupled pattern `xstyra` is already building toward:

1. **MXCuBE-Web (`mxcube/mxcubeweb` + `mxcube/mxcubecore`)** — ESRF, MAX IV, SOLEIL, DESY, Elettra.
   - `mxcubecore` (Python hardware layer, analogous to `xstyra`) → Flask + Flask-SocketIO → **React + Redux + Fabric.js** HTML5 `<canvas>` (sample video, crystal centering, raster grid overlays).
2. **ESRF Daiquiri (`gitlab.esrf.fr/ui/daiquiri`) + H5Web (`silx-kit/h5web`)** — ESRF multi-technique beamline web UI.
   - Python backend (REST + WebSockets + `h5grove` HDF5 slicing) → **React + Redux** + **`@h5web/lib`** (React Three Fiber / WebGL2 scientific matrix & diffraction viewer).
3. **Diamond Light Source (`DiamondLightSource/blueapi` + `daedalus` + `sci-react-ui`)** — UK national synchrotron.
   - **FastAPI** ("Bluesky-as-a-service") + PVWS (EPICS PV WebSockets) → **React + TypeScript** (`SciReactUI`).

**Key takeaway:** `xstyra` already mirrors `mxcubecore` / `blueapi`'s core hardware-service boundary. Pairing it with a modern web gateway and Canvas/WebGL browser UI puts `mxdc` squarely in line with international MX standards.

---

## 4. Candidate Architecture Proposals

### Proposal 1: Decoupled FastAPI Web Gateway + Modern TypeScript SPA *(Recommended Overall)*

```mermaid
flowchart LR
    subgraph Xstyra["xstyra-server (Headless Python Daemon)"]
        GLib["Daemon GLib.MainLoop"]
        BL["MXBeamline (Devices, Microscope, Beam, Engines)"]
        SZ["szrpc EngineServer (RPC + @control + XPUB/XSUB)"]
        GLib --- BL
        BL --- SZ
    end

    subgraph Gateway["FastAPI / Uvicorn Web Gateway (Pure asyncio)"]
        API["REST API (Engine Runs, Forms, Files, Reports)"]
        WS["Telemetry & Control WS (5-10 Hz + Priority @control Stop)"]
        Med["Media Bridge (Redis/Axis MJPEG/WS, mxio/ZMQ Tiles)"]
        Auth["MxLIVE/OIDC Auth & Single-Operator Control Seat"]
    end

    subgraph Client["Browser / PWA (TypeScript SPA)"]
        UI["React 19 + Vite + Tailwind/shadcn + Zustand"]
        Vid["Canvas2D / Konva: Microscope Video + 6-Layer Overlays"]
        Diff["@h5web/lib (WebGL2): Diffraction Viewer"]
        Plots["uPlot / ECharts: Scans & Strip Charts"]
        SVG["SVG Dewar Map + Periodic Table + Native Report iframe"]
    end

    SZ <-->|"szrpc TCP / XPUB-XSUB"| Gateway
    Gateway <-->|"HTTPS / WSS / Binary"| Client
```

#### Concrete Technology Mapping
- **Backend Gateway:** Pure-`asyncio` FastAPI + Uvicorn + Pydantic v2 (no GLib needed in the web process when using Topology A!). OpenAPI schema auto-generates TypeScript API types (`openapi-typescript`), keeping `DataForm`/`GridSettings`/`ManualAlignment` payloads strictly typed end-to-end.
- **Frontend Framework:** **React 19 + TypeScript + Vite** (primary choice to reuse **`@h5web/lib`** directly and align with MXCuBE-Web / Daiquiri / Diamond). *Sub-variants:* **Vue 3** or **Svelte 5** reduce boilerplate if you prefer writing a ~400-line custom WebGL2 diffraction viewer instead of using `@h5web/lib`.
- **`mxdc` Subsystem Mapping:**
  - *`Microscope` + 6 overlays:* MJPEG / WS `createImageBitmap` + **Konva** (or `<canvas>` + SVG overlay) submitting stateless pixel/normalized clicks to `xstyra`'s `ManualAlignment` engine and `MeshScan` grids.
  - *`Detector` Diffraction Viewer:* **`@h5web/lib`** (`VisCanvas` + `HeatmapMesh` + SVG/Canvas resolution rings & XDS spots) fed downsampled/ROI 16-bit typed arrays from Media Bridge + RPC for exact hover `I` and 5×5 Bresenham line-profile.
  - *Plots & Strip Charts:* **uPlot** (240 ms / 500 ms `Tuner`/`Hygrostat` strip charts & live `StepScan`/`FlyScan`) + **Plotly.js** or **ECharts** (multi-Y `XRF`/`XANES`/MAD with zoom/pan/save + 2D `MeshScan` heatmaps).
  - *Domain Controls:* TanStack Table (`SampleStore`), Pydantic-backed `DataForm`, SVG Dewar Map (reusing normalized geometry from `mxdc/utils/automounter.py`), CSS Grid Periodic Table (`xstyra/data/emissions.py`), sandboxed `<iframe>` + SSE log tail for `Analysis`.

#### Pros
- **Matches `xstyra`'s exact separation of concerns:** Keeps `xstyra-server` cleanly decoupled from web presentation; pure-`asyncio` FastAPI gateway runs natively on `uvloop` without GLib loop friction.
- **Uncompromised 60 fps Canvas/WebGL performance:** Handles 6-layer 3D-projected video overlays, pointer-drag raster boxes, GPU contrast/LUT on 4k×4k diffraction frames, and high-rate plots natively.
- **Direct reuse of `@h5web/lib`:** Saves months of custom WebGL2 scientific viewer engineering and matches ESRF/PaNOSC/Diamond standards.
- **Deterministic safety & real-time control:** Dedicated WS/REST control routes map directly to `xstyra.server`'s `@control` RPCs without media head-of-line blocking; clean hold-to-jog dead-man heartbeats and disconnect banners.
- **Highest longevity & zero UI vendor lock-in:** Standard HTTP/WebSocket contract allows future UI rewrites or secondary clients (mobile/tablet/hutch displays) without touching `xstyra`.

#### Cons
- **Dual-language stack & build chain:** Requires maintaining Python (`uv`) plus TypeScript/Node (`pnpm`/Vite) and coordinating frontend builds in deployment.
- **More initial UI scaffolding:** Routing, auth guards, state store, WS reconnect, and form components must be wired explicitly.
- **Frontend skillset dependency:** Slower iteration if maintained solely by Python scientists without TypeScript/React familiarity.

#### Detailed Reasoning
You have already done the hardest architectural work by cleanly separating `xstyra` + `xstyra-server` from GTK. Pairing `xstyra-server` with a decoupled FastAPI + TypeScript/React SPA completes that architecture cleanly, gives the highest performance ceiling for the two hardest widgets (`Microscope` overlays and `Detector` viewer), and positions the stack for a 15+ year beamline lifespan.

---

### Proposal 2: NiceGUI (Python-First FastAPI + Vue/Quasar) + Custom Vue/Canvas Components *(Best for Small Python-Only Team)*

```mermaid
flowchart LR
    subgraph Xstyra["xstyra-server (or Direct In-Process Beamline)"]
        BL["MXBeamline + GLib.MainLoop"]
        SZ["szrpc EngineServer + XPUB/XSUB"]
        BL --- SZ
    end

    subgraph Web["NiceGUI Server (Python: FastAPI + Socket.IO + Quasar)"]
        NG["~85-90% UI in Python (Setup, Samples, Data, Scans, Chat, Analysis)"]
        Med["FastAPI Routes (/video, /diffraction, /api/stop, /reports)"]
        Custom["2 Custom Vue/JS Components (MicroscopeCanvas, DiffractionViewer)"]
    end

    subgraph Client["Browser / PWA (or Optional pywebview Window)"]
        Vue["Vue 3 + Quasar SPA (auto-served, zero npm build)"]
        Canvas["Local JS Canvas2D / WebGL2 for Video & Diffraction"]
        Vue --- Canvas
    end

    SZ <-->|"szrpc client + XPUB"| Web
    Web <-->|"Socket.IO + HTTP Media"| Client
    Custom -.->|"Mounted as Vue components"| Canvas
```

#### Concrete Technology Mapping
- **~85–90% pure Python UI:** `Setup`, `Samples`, `Data`/`Automation` forms, `StatusPanel`, `Diagnostics` (bound to `xstyra` health bitmasks), `Cryostat`/`Hygrostat`, `Chat`, `Analysis` (`ui.element('iframe')`), `PeriodicTable`, and `DewarMap` (`ui.interactive_image` / SVG) authored directly in Python with Quasar widgets (`ui.table`, `ui.tabs`, `ui.dialog`, `ui.plotly`/`ui.echart`).
- **~10–15% Targeted Custom Vue/JS Components (`ui.element(..., component='...')`):**
  - `MicroscopeCanvas` (`.js`/`.vue`): Local 60 fps `<canvas>`/SVG overlay layer over MJPEG/WS video; emits only committed actions (`ManualAlignment` clicks, `GridSettings` boxes, saved points) to Python.
  - `DiffractionCanvas` (`.js`/`.vue`): Local Canvas/WebGL2 diffraction viewer with GPU contrast/LUT, zoom stack, resolution rings, and XDS spots, querying NiceGUI's FastAPI routes for ROI tiles, pixel hover, and line profiles.
- **Native FastAPI router (`from nicegui import app`):** Hosts `/api/stop` (calling `EngineClient.stop()`), `/video/{cam}` MJPEG/WS streams, `/diffraction/tile`, and static report directories directly alongside NiceGUI pages.

#### Pros
- **Stays overwhelmingly in Python with zero mandatory Node/npm build:** Beamline scientists who already author `xstyra` can edit forms, tabs, tables, and device bindings in Python immediately.
- **Full FastAPI escape hatch underneath:** Unlike opaque Python dashboards, NiceGUI exposes FastAPI/Starlette directly for high-throughput binary media, MJPEG streams, and non-blocking `@control` stop endpoints.
- **Clean JS escape hatch for the hard 20%:** Official custom Vue component support keeps 60 fps pointer/canvas interaction local in the browser without Python round-trips per mousemove.
- **Proven in robotics & real-time lab control:** Built specifically by Zauberzeug for hardware control UIs (cameras, joysticks, telemetry).
- **Optional `native=True` desktop window:** Works in standard browsers/PWA and can optionally launch a `pywebview` window (though browser mode is preferred for multi-client control).

#### Cons
- **No native `@h5web/lib`:** NiceGUI is Vue 3-based, so ESRF's React `@h5web/lib` cannot be embedded natively (requires a custom WebGL2/Canvas Vue component or iframe).
- **Per-client server UI tree memory:** NiceGUI tracks DOM element trees per connected session (`Client.instances`); 10 Hz `Device` telemetry to N clients must mutate bound values/batched updates rather than triggering `@ui.refreshable` DOM rebuilds.
- **Socket.IO care on continuous controls:** Hold-to-jog `Tuner` and sliders still need client-side throttling and backend dead-man watchdogs.
- **Tighter framework coupling:** UI structure is coupled to NiceGUI/Quasar's Python builder API rather than a standalone REST/WS SPA contract.

#### Detailed Reasoning
NiceGUI is the **strongest pragmatic choice if `mxdc`/`xstyra` will be maintained exclusively by a small Python team without dedicated frontend engineers**. It mirrors `mxdc`'s 80/20 complexity profile: ~80% rich forms/tables/status/plots/reports become concise Python, while the ~20% interactive Canvas/WebGL surfaces sit cleanly inside two self-contained Vue/JS components backed by FastAPI routes talking to `xstyra-server`.

---

### Proposal 3: Reflex (Python-Compiled React/Next.js + FastAPI)

#### Architecture
- Layouts, tables, forms, and shared multi-client state (`rx.SharedState` linked per beamline) are authored in Python and compiled into a **React / Next.js** SPA talking to FastAPI over WebSockets (JSON state diffs), backed by `xstyra-server`.
- Wraps React packages—including **`@h5web/lib`** and `react-konva`—directly via `rx.Component` subclasses.

#### Pros
- Only Python-first framework that can natively wrap `@h5web/lib` without iframes.
- `rx.SharedState` maps conceptually to synchronized multi-user beamline state.
- Declarative React component model in Python.

#### Cons
- **Keeps full Node/Next.js build complexity** (slow compiles, opaque JS/React build errors leaking through Python wrappers) without giving the debugging clarity of direct TypeScript.
- **State-diff WebSocket overhead:** 10 Hz EPICS telemetry across dozens of `Device`s and hold-to-jog interactions fight Reflex's `rx.State` diff loop and force escape hatches to custom JS/FastAPI anyway.
- **Framework/compiler lock-in:** Rapidly evolving API and higher debugging friction when wrapping complex WebGL/Three.js components (`@h5web/lib` with custom overlays).

#### Detailed Reasoning
If you are willing to take on React + Node build tooling to use `@h5web/lib`, **Proposal 1 (direct TypeScript + React)** is cleaner and far easier to debug. If you want Python-first without Node, **Proposal 2 (NiceGUI)** is far simpler.

---

### Proposal 4: FastAPI + HTMX / SSE (Hypermedia) + Targeted JS Islands

#### Architecture
- Server-rendered HTML (Jinja2/FastHTML) + HTMX (`hx-get`/`hx-post`, `hx-ext="sse"`) handles tabs, forms, `SampleStore` tables, status badges, diagnostics, and chat, talking to `xstyra-server`.
- Three standalone ES-module/Web-Component islands handle `<xstyra-microscope>`, `<xstyra-diffraction>`, and `<xstyra-plot>`.

#### Pros
- Minimal/zero JS build pipeline; trivial browser debugging.
- Single Python source of truth for `DataForm` physics and server-authoritative interlocks.
- Natural SSE fit for `commands.log`, status bars, and diagnostics.

#### Cons
- **Cross-island coordination friction:** `mxdc` tightly couples panels (dragging a raster box on `<xstyra-microscope>` updates `RasterForm`; double-clicking a `MeshScan` cell moves `goniometer` and loads a frame in `<xstyra-diffraction>`; picking a periodic-table element updates `XRF`/`XANES` bounds and plot overlays). Coordinating 3 JS islands + HTMX DOM fragments quickly recreates an ad-hoc client event bus.
- **Live-form swap hazards:** 10 Hz HTML swaps can clobber focused setpoint inputs unless tightly scoped.
- **No `@h5web/lib` reuse.**

#### Detailed Reasoning
Best for simpler form-driven tools, but for a dense, tightly cross-linked MX cockpit, Proposal 1 (SPA) or Proposal 2 (NiceGUI) scales much more cleanly.

---

### Orthogonal Packaging Lens: Browser / PWA vs. Desktop WebView (`pywebview`, Tauri, Electron)

| Packaging Mode | Pros | Cons |
|---|---|---|
| **Browser / PWA (Recommended Default)** | Zero install; identical UX in control room (`chromium --app=...` frameless kiosk) and remote laptops; hardware-accelerated Chromium WebGL2; multi-observer ready. | Requires TLS reverse proxy (Nginx/Caddy), MxLIVE/OIDC auth, and scoped server-side file browser. |
| **`pywebview` / NiceGUI `native=True`** | Tiny footprint, zero Node/Rust. | Uses `WebKitGTK` on Linux (weaker WebGL2/Canvas parity vs Chromium); local-only unless also served over LAN. |
| **Electron** | Bundled Chromium consistency. | ~100+ MB RAM/disk per window + Node packaging overhead; redundant when workstations already have Chrome/Firefox. |
| **Tauri** | Tiny binary, strong security model. | Adds a **third language (Rust)** for zero benefit over a Python `xstyra` backend, and still uses `WebKitGTK` on Linux. |

---

## 5. Evaluated Alternatives Ruled Out

| Alternative | Why Ruled Out for `mxdc` / `xstyra` |
|---|---|
| **GTK3/GTK4 Broadway (`gtk3-broadwayd`)** | Experimental single-display daemon: no auth, no multi-seat isolation (all browsers share one cursor), poor video/diffraction bandwidth, retains GTK3/Glade debt. |
| **Streamlit / Gradio** | Script-rerun model is fundamentally incompatible with persistent `Beamline` state, 10 Hz EPICS telemetry, hold-to-jog `Tuner`, and interactive Canvas overlays. |
| **Plotly Dash** | Stateless HTTP callback model is awkward for push-driven 10 Hz `Device` telemetry, `XPUB`/`XSUB` streaming, custom video canvases, and non-blocking hardware aborts. |
| **HoloViz Panel / Solara** | Strong for notebook/data dashboards, weaker ergonomics for dense real-time beamline cockpits (nested option popovers, hold-to-jog, control-seat locking, 6-layer video overlays). |
| **Kitware Trame** | Optimized for 3D VTK/ParaView/HPC server-side rendering; unnecessary weight when `mxdc` only needs 2D optical video, 2D diffraction matrices, and 1D/2D plots. |

---

## 6. Cross-Cutting Technical Designs (Aligned with `xstyra`)

### 6.1 Extending `xstyra.server` for Web Gateways (Topology A)
To let any web frontend (Proposal 1–4) consume `xstyra-server` cleanly without bypassing `Beamline` safety:
1. **Throttled `Device` Telemetry Broadcasts:** Extend `EngineService` (or add a companion `TelemetryService` in `xstyra.server`) to attach to discovered `Beamline` `Device`s, coalesce high-rate numeric signals (e.g., `I0`, `I1`, `position`, `temperature`) at 5–10 Hz, pass discrete transitions (`busy`, `active`, `health`, `mode`, `shutter`, `zoom`, `scale`, `beam_center`) immediately, and publish on `device.<path>.<signal>` over the existing `XPUB` socket (`port + 2`), plus a `snapshot()` RPC returning all current `Device` states on initial connect/reconnect.
2. **Thin Interactive Control `Engine`s (Preserving ADR-0009):** Wrap interactive beamline actions currently done directly on devices in `mxdc` as small auto-discovered `Engine`s (`MovePositioner`, `SwitchMode`, `SetBeam`, `ControlShutter`, `StepTuner`, `AnnealCryostat`, `SetHygrostat`). For non-hazardous camera/UI-only adjustments (`Microscope` lighting, `PTZCamera` pan/zoom/presets) that should work even while a scan holds `beamline.lock`, provide an explicit non-locking `auxiliary` channel or separate lock scope.
3. **Reconnect-Resilient `szrpc` Gateway Adapter:** Because `EngineClient` does not auto-reconnect ([ADR-0010](file:///home/michel/Projects/xstyra/docs/adr/0010-szrpc-signal-broadcast-proxy.md)), the web gateway monitors `szrpc` heartbeats, automatically reconnects/resubscribes on drop, re-fetches `status()` + `snapshot()`, and broadcasts a `backend_disconnected` banner to browsers while down.

### 6.2 Live Video Pipeline (`Microscope` & Hutch `Camera`s)
- **LAN / Fast VPN (Zero Transcode):** Media Bridge reads `REDISCamera` / `MJPGCamera` / `AxisPTZCamera` once per camera (avoiding N× load on Redis/cameras) and fans out MJPEG or binary WebSocket JPEG frames + synchronized metadata (`get_mm_per_pixel()`, `get_beam_center()`, `get_size()`, `invert_x`, `invert_y` from `Microscope` per [ADR-0013](file:///home/michel/Projects/xstyra/docs/adr/0013-microscope-device-group.md)). Clicks/drags submit normalized coordinates directly to `ManualAlignment` ([ADR-0012](file:///home/michel/Projects/xstyra/docs/adr/0012-alignment-locator-and-schemes.md)).
- **Optional WAN Mode:** Place **MediaMTX** (on-demand FFmpeg H.264 transcoding) in front of camera streams and consume via **WebRTC / WHEP** (`<video>` underneath the `<canvas>` overlay) for remote users on constrained links.

### 6.3 Diffraction Image Viewer Pipeline (`Detector` `FileMonitor` / `StreamMonitor`)
- **Live Collection (≤10 Hz):** Media Bridge consumes `mxio` frames from `StreamMonitor` (Eiger ZMQ) or `FileMonitor` (disk), applies bad-pixel masking, and serves downsampled display frames (~1024×1024) as compressed 16-bit TypedArrays for GPU WebGL2 contrast/LUT (`@h5web/lib` or custom shader), with an 8-bit WebP fallback for low-bandwidth WAN.
- **Interactive Inspection:** Zooming >1× fetches full-resolution ROI crops from the cached frame; hover computes `(X, Y, d Å)` client-side and reads raw `I` from the ROI buffer (or debounced `/diffraction/pixel`); right-drag sends `(x0, y0, x1, y1)` to `/diffraction/profile` for 5×5 Bresenham line profiles plotted in uPlot/Canvas; resolution rings and XDS spots render as vector overlays.

### 6.4 Safety, Hold-to-Jog & Single-Operator Control Seat
- **Priority Abort Channel:** Dedicated REST/WS `/api/stop` calling `xstyra.server`'s `@control` `stop` RPC (already bypasses the busy worker queue per [ADR-0009](file:///home/michel/Projects/xstyra/docs/adr/0009-szrpc-remote-engine-server.md)).
- **Hold-to-Jog Dead-Man Watchdog:** `Tuner` jogging requires a 100 ms client heartbeat while held; gateway aborts jogging automatically if no heartbeat arrives within 250 ms or on WS close.
- **Single-Operator Control Seat:** Server-managed operator lock inside the Web Gateway: 1 active `operator` holds write access (sending `run_engine` / interactive controls); unlimited `observer` clients view telemetry, video, diffraction, and plots read-only; `staff` (`admins` / OIDC role) can claim or transfer control with audit logging.

---

## 7. Decision Guide & Recommended Migration Roadmap

### Choosing Between Proposal 1 and Proposal 2
- **Choose Proposal 1 (FastAPI Web Gateway + React/TypeScript + `@h5web/lib`)** if you have or will build TypeScript/React capacity, want direct `@h5web/lib` reuse, and prioritize maximum long-term decoupling and synchrotron community alignment.
- **Choose Proposal 2 (NiceGUI + 2 Custom Vue/Canvas Components)** if `xstyra` + the new GUI will be maintained strictly by a small Python team, minimizing dual-language toolchain overhead is paramount, and you are comfortable maintaining two focused Vue/JS Canvas/WebGL components.

### Phased Migration Roadmap (Building Directly on `xstyra`)

1. **Phase 1 — Extend `xstyra.server` + High-Risk Media Spike (2–3 Weeks, Against `tests/data/config/sim1.py`)**
   - Add throttled `device.<path>.<signal>` XPUB broadcasts + `snapshot()` RPC to `xstyra.server` (plus an ADR documenting device telemetry & interactive control `Engine`s).
   - Build a focused spike testing **only** the 3 hardest surfaces over `xstyra-server` (`sim1.py`):
     1. `Microscope` live video + 6-layer Canvas overlays + stateless `ManualAlignment` clicks + `GridSettings` drag box.
     2. 10 Hz `SimDetector`/`Eiger` diffraction viewer (contrast scroll, zoom, resolution rings, Bresenham line profile).
     3. 10 Hz `Device` telemetry fan-out + `Tuner` dead-man watchdog + `@control` instant `stop`.
   - Use this spike to validate Proposal 1 vs. Proposal 2 ergonomically with the team before committing to full UI build-out.

2. **Phase 2 — Port Remaining Core Workflows & Launch Read-Only / Staff Pilot**
   - Port remaining non-UI logic from `mxdc` into `xstyra` (or the Web Gateway domain layer): `Automator`, `SampleStore`, concrete Redis `Chat`, `MAD`/`chooch` orchestration, `DataForm` physics validators, `Analysis` report indexing.
   - Ship read-only beamline monitoring, web `imgview` (`/viewer`), native `Analysis` HTML report viewer + SSE `commands.log`, and staff `hutchviewer` (`/hutch`) alongside GTK `mxdc`. Validate MxLIVE/OIDC auth and scoped server file browsing.

3. **Phase 3 — Full Interactive Cutover & GTK3 Retirement**
   - Implement full `Setup`, `Samples` (with SVG Dewar Map), `Data` (`Interactive`, `MeshScan`/`Rastering`, `Automation`), `Scans` (`XRF`, `XANES`/MAD + Periodic Table), and `Chat`.
   - Enable single-operator control-seat arbitration; run shadow staff beamtime, then retire GTK3 `mxdc`, `hutchviewer`, `imgview`, and Glade `.ui` files.

---

## 8. Primary Sources & References

### `xstyra` Codebase & ADRs (`../xstyra`)
- Glossary & architecture: [`GLOSSARY.md`](file:///home/michel/Projects/xstyra/GLOSSARY.md), [`CONTEXT.md`](file:///home/michel/Projects/xstyra/CONTEXT.md), [`pyproject.toml`](file:///home/michel/Projects/xstyra/pyproject.toml), [`docs/source/guides/remote-server.rst`](file:///home/michel/Projects/xstyra/docs/source/guides/remote-server.rst)
- Architecture Decision Records: [`ADR-0001`](file:///home/michel/Projects/xstyra/docs/adr/0001-consolidated-device-group.md), [`ADR-0003`](file:///home/michel/Projects/xstyra/docs/adr/0003-gobject-reactive-core.md), [`ADR-0006`](file:///home/michel/Projects/xstyra/docs/adr/0006-extensible-health-bitmask-model.md), [`ADR-0008`](file:///home/michel/Projects/xstyra/docs/adr/0008-hierarchical-device-labeling.md), [`ADR-0009`](file:///home/michel/Projects/xstyra/docs/adr/0009-szrpc-remote-engine-server.md), [`ADR-0010`](file:///home/michel/Projects/xstyra/docs/adr/0010-szrpc-signal-broadcast-proxy.md), [`ADR-0011`](file:///home/michel/Projects/xstyra/docs/adr/0011-remote-engine-discovery-and-resolution.md), [`ADR-0012`](file:///home/michel/Projects/xstyra/docs/adr/0012-alignment-locator-and-schemes.md), [`ADR-0013`](file:///home/michel/Projects/xstyra/docs/adr/0013-microscope-device-group.md)
- Implementation: [`src/xstyra/server/server.py`](file:///home/michel/Projects/xstyra/src/xstyra/server/server.py), [`src/xstyra/server/client.py`](file:///home/michel/Projects/xstyra/src/xstyra/server/client.py), [`src/xstyra/beamlines/mx.py`](file:///home/michel/Projects/xstyra/src/xstyra/beamlines/mx.py), [`src/xstyra/comm/ca.py`](file:///home/michel/Projects/xstyra/src/xstyra/comm/ca.py), [`src/xstyra/devices/video/base.py`](file:///home/michel/Projects/xstyra/src/xstyra/devices/video/base.py), [`src/xstyra/devices/detector/monitor.py`](file:///home/michel/Projects/xstyra/src/xstyra/devices/detector/monitor.py), [`src/xstyra/services/lims.py`](file:///home/michel/Projects/xstyra/src/xstyra/services/lims.py)

### `mxdc` UI Audit Sources
- Entrypoints: [`mxdc/mxdcapp.py`](file:///home/michel/Projects/mxdc/mxdc/mxdcapp.py), [`mxdc/hutchapp.py`](file:///home/michel/Projects/mxdc/mxdc/hutchapp.py), [`mxdc/imageapp.py`](file:///home/michel/Projects/mxdc/mxdc/imageapp.py), [`mxdc/consoleapp.py`](file:///home/michel/Projects/mxdc/mxdc/consoleapp.py)
- Widgets & controllers: [`mxdc/widgets/video.py`](file:///home/michel/Projects/mxdc/mxdc/widgets/video.py), [`mxdc/widgets/imageviewer.py`](file:///home/michel/Projects/mxdc/mxdc/widgets/imageviewer.py), [`mxdc/widgets/imagewidget.py`](file:///home/michel/Projects/mxdc/mxdc/widgets/imagewidget.py), [`mxdc/widgets/plotter.py`](file:///home/michel/Projects/mxdc/mxdc/widgets/plotter.py), [`mxdc/widgets/ticker.py`](file:///home/michel/Projects/mxdc/mxdc/widgets/ticker.py), [`mxdc/widgets/datawidget.py`](file:///home/michel/Projects/mxdc/mxdc/widgets/datawidget.py), [`mxdc/controllers/microscope.py`](file:///home/michel/Projects/mxdc/mxdc/controllers/microscope.py), [`mxdc/controllers/datasets.py`](file:///home/michel/Projects/mxdc/mxdc/controllers/datasets.py), [`mxdc/controllers/common.py`](file:///home/michel/Projects/mxdc/mxdc/controllers/common.py), [`mxdc/controllers/analysis.py`](file:///home/michel/Projects/mxdc/mxdc/controllers/analysis.py)

### External Primary Sources
- **MXCuBE-Web & MXCuBE Core:** https://github.com/mxcube/mxcubeweb and https://github.com/mxcube/mxcubecore
- **ESRF H5Web (`@h5web/lib`):** https://github.com/silx-kit/h5web and https://h5web.panosc.eu/docs/
- **ESRF Daiquiri & Daiquiri UI:** https://gitlab.esrf.fr/ui
- **Diamond Light Source BlueAPI, Daedalus, SciReactUI:** https://github.com/DiamondLightSource/blueapi, https://github.com/DiamondLightSource/daedalus, https://github.com/DiamondLightSource/sci-react-ui
- **PyGObject `gi.events.GLibEventLoopPolicy` Docs:** https://pygobject.gnome.org/guide/asynchronous.html
- **GTK Broadway Backend Docs:** https://docs.gtk.org/gtk4/broadway.html
- **NiceGUI Docs & Custom Vue Components:** https://nicegui.io/documentation and https://github.com/zauberzeug/nicegui/tree/main/examples/custom_vue_component
- **Reflex Docs (`rx.SharedState` & Wrapping React):** https://reflex.dev/docs/state-structure/shared-state/ and https://reflex.dev/docs/wrapping-react/overview/
- **FastHTML & HTMX Docs:** https://docs.fastht.ml/ and https://htmx.org/docs/
- **MediaMTX (WebRTC/WHEP) Docs:** https://mediamtx.org/docs/ and https://github.com/bluenviron/mediamtx
- **Kitware Trame / HoloViz Panel / Solara Docs:** https://kitware.github.io/trame/, https://panel.holoviz.org/, https://solara.dev/
- **pywebview / Tauri / Electron Architecture Docs:** https://pywebview.flowrl.com/, https://v2.tauri.app/, https://www.electronjs.org/docs/latest/
