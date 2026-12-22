<div align="center">

# Fabloom-Plus

### Turn AI Into a Disciplined Hardware Engineer — Not Just Generating Files, Shipping Fab-Ready PCBs

A local AI hardware engineering workbench for **KiCad 10** and **EasyEDA Pro**<br>
**13 Specialized Hardware Skills** · **27+ AI Coding Clients** · Real Native EDA Checks, SPICE Simulation & Live Supply-Chain Costing

[![npm](https://img.shields.io/npm/v/%40zzqbiv05cx%2Ffabloom?label=npm&color=cb3837)](https://www.npmjs.com/package/@zzqbiv05cx/fabloom)
[![GitHub Release](https://img.shields.io/github/v/release/aini123152011/Fabloom-Plus?label=release&color=087e70)](https://github.com/aini123152011/Fabloom-Plus/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/aini123152011/Fabloom-Plus/publish.yml?branch=main&label=CI)](https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776ab)](pyproject.toml)
[![EDA Support](https://img.shields.io/badge/EDA-KiCad%2010%20%7C%20EasyEDA%20Pro-0f766e)](#dual-eda-engines--27-ai-clients)

[简体中文](README.md) | **English**

[Why Fabloom-Plus](#-why-fabloom-plus) · [Real-World Board](#-real-world-showcase-fabloom-buddy-v020) · [Quick Start](#-3-minute-quick-start) · [13 Built-In Skills](#-13-built-in-engineering-skills) · [Full Guide (CN)](docs/guide.md)

</div>

<br>

<table>
  <tr>
    <td width="58%" align="center">
      <a href="docs/assets/buddy-020-schematic.png">
        <img src="docs/assets/buddy-020-schematic.png" alt="Fabloom Buddy v0.2.0 native single-sheet A3 schematic in EasyEDA Pro" width="100%" />
      </a>
      <sub><b>Single-Sheet A3 6-Zone Schematic</b> (EasyEDA Pro native · 0 ERC errors)</sub>
    </td>
    <td width="42%" align="center">
      <a href="docs/assets/buddy-020-pcb-front.png">
        <img src="docs/assets/buddy-020-pcb-front.png" alt="Fabloom Buddy v0.2.0 4-layer ENIG PCB front render" width="100%" />
      </a>
      <sub><b>55 × 55 mm 4-Layer ENIG PCB</b> (0 DRC errors · 91.2 Ω USB · 0 silkscreen collisions)</sub>
    </td>
  </tr>
</table>

<p align="center">
  <i>Real hardware built from scratch and sent to fabrication with Fabloom-Plus: <b>Fabloom Buddy v0.2.0</b> (ESP32-S3 4-layer voice robot mainboard).</i>
</p>

---

## ⚡ Why Fabloom-Plus?

Asking a general-purpose coding agent to generate schematics or PCB scripts usually looks convincing — until the board comes back dead. Hallucinated pinouts, dangling wires, silkscreen over pads, hidden MOQ cost blowups, and lost context across sessions ruin real hardware iterations.

**Fabloom-Plus puts hard engineering gates, native EDA verification, and live supply-chain math directly inside your AI coding client:**

| General-Purpose AI on Hardware | With Fabloom-Plus |
| --- | --- |
| **Guesses IC pinouts & footprints** from memory — instant magic smoke | Reads vendor PDF datasheets, binds exact revision & physical page citations, and verifies every pin against native symbols |
| **Outputs files without visual or rule verification** — unrouted nets & messy silkscreen | Runs native KiCad 10 / EasyEDA Pro ERC & DRC + exports high-res schematic/board renders for visual audit |
| **Paper BOM illusion** — prototype orders blow past budget due to MOQs & multiples | Queries live LCSC/JLC domestic stock, tiered pricing, MOQs, and packaging multiples for real batch procurement totals |
| **Edits silently break prior work** — manual board tweaks invalidate old checks | Snapshots before every revision, diffs footprints/nets after edits, and flags stale verification evidence |
| **Context resets across sessions or IDEs** — nobody remembers why a part was chosen | Stores specs, contracts, decisions, checks, and bring-up evidence in the local product folder for seamless handoff |
| **Hardware, firmware, and enclosure drift apart** — mismatched pins & dimensions | Single source-of-truth engineering contracts; hardware-first by default, with opt-in simulation, firmware, enclosure & host tools |

---

## 🧭 End-to-End Hardware Engineering Loop

Describe what you want in natural language inside your AI client. The `fabloom-design` entry skill orchestrates the right stage skills and executes real checks through the local CLI and official EDA tools:

```mermaid
flowchart LR
    A["1. Requirements & Budget<br/>fabloom-brainstorm"] --> B["2. Datasheets & Contracts<br/>datasheet + electrical"]
    B --> C["3. Native Schematic & PCB<br/>KiCad 10 / EasyEDA Pro"]
    C --> D["4. Native ERC/DRC & Visual Audit<br/>Rules + High-Res Renders"]
    D --> E["5. Stock & Batch Costing<br/>fabloom-sourcing"]
    E --> F["6. Manufacturing & Bring-Up<br/>Gerber / BOM / CPL / Trials"]

    C -. "Opt-in System Modules" .-> G["Ngspice Sim · Firmware · Enclosure · Host App"]
    F -. "Revisions & Handoff" .-> H["Snapshots & Impact Analysis<br/>fabloom-continue"]
```

---

## 🏆 Real-World Showcase: Fabloom Buddy v0.2.0

Rather than a hypothetical demo, **Fabloom Buddy v0.2.0** (an ESP32-S3 desktop voice assistant mainboard) was designed, cross-verified across both **KiCad 10** and **EasyEDA Pro**, and released for fabrication using Fabloom-Plus:

| Verification Metric | Verified Result |
| --- | --- |
| **Board & Stackup** | `55 × 55 mm`, R3 corners, 4-layer FR-4 (1.6 mm), `JLC04161H-3313` stackup, ENIG finish |
| **Cross-EDA Netlist Parity** | **177 logical pins / 37 active nets** verified pin-for-pin across KiCad 10 and EasyEDA Pro native builds |
| **Native Rules & Visual Audit** | Native ERC: **0 errors** · Native DRC: **0 errors** · Unrouted ratsnest: **0** · Silkscreen on pads/vias: **0** |
| **USB Differential Integrity** | Top-layer `0.16 / 0.24 mm` pair over continuous L2 GND plane, 2D EM model **91.2 Ω** (avoids ¥200 tight-tolerance fee) |
| **Boundary Simulation** | Ngspice corner sweeps pass for 5 V bus, 3.3 V buck rail (`3.129–3.367 V`), and soft-start EN ramp |
| **Sourcing & Fab Readiness** | All 26 BOM part numbers verified in-stock across domestic JLC/LCSC warehouses; Gerber / BOM / CPL verified & ordered |

<details>
<summary>Inspect Fabloom Buddy v0.2.0 PCB Bottom Layer Render (L4 auxiliary routing & ground return)</summary>
<p align="center">
  <img src="docs/assets/buddy-020-pcb-back.png" alt="Fabloom Buddy v0.2.0 4-layer ENIG PCB bottom render" width="420" />
</p>
</details>

---

## 🚀 3-Minute Quick Start

### Prerequisites
- **Runtime**: Node.js 18.17+ and [uv](https://docs.astral.sh/uv/getting-started/installation/) (or Python 3.12+ with `venv` and `pip` alongside Node.js).
- **Official Local EDA** (install either or both): [KiCad 10](https://www.kicad.org/download/) or [EasyEDA Pro](https://pro.lceda.cn/).

### Step 1: Initialize Your Hardware Workspace

```sh
npx @zzqbiv05cx/fabloom@latest init
```

The interactive installer auto-detects installed AI clients (use arrow keys to navigate, space to toggle, enter to confirm) and installs all 13 skills and workspace rules. Runtime dependencies are fetched automatically on first launch.

### Step 2: Reopen Your AI Client and Start Designing in Natural Language

Try any of these real-world prompts right away:

> **🆕 Create a New Board From Scratch**
> Use Fabloom to create a USB-C powered dual-channel 5 V fan controller in `products/fan`. Hardware only for rev 1, 5 prototype boards, BOM budget 35 CNY per board. Compare simultaneous vs staggered fan startup power budgets first and list any parameters I need to confirm.

> **🛠️ Re-Verify After Manual Board Edits**
> Continue `products/fan`. I manually moved the USB-C connector from the front edge to the rear edge. Check PCB only this round: list modified files since the last handoff, checks that must be re-run, and test records that remain valid.

> **💰 Audit Real Batch Costs & Optimize BOM**
> Compare real procurement totals for `products/fan` at 5 prototype boards vs 100 production units (including MOQs, packaging multiples, and live stock). If per-board cost exceeds 35 CNY, propose electrically safe cost-down swaps.

### Step 3: Optional Global CLI

If you frequently run terminal diagnostics, pricing, or handoff commands directly:

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom doctor --profile core   # Verify built-in skills, rules, and environment health
fabloom status                  # Inspect connected clients, installed version, and managed files
```

> See [Windows Quick Start](docs/guide.md#windows-快速开始) and [CLI Command Reference](docs/guide.md#命令和工具) in the full guide.

---

## Dual EDA Engines & 27+ AI Clients

### Native Dual-EDA Support

Fabloom-Plus avoids proprietary lock-in — it reads and writes native project files and validates through official toolchains:

| Official EDA | Initialize Product | Check Toolchain | Native Capabilities |
| --- | --- | --- | --- |
| **[KiCad 10](https://www.kicad.org/download/)** | `fabloom init products/my-board` | `fabloom doctor --profile kicad` | Uses `kicad-cli` for real netlist export, native ERC/DRC, SVG/PNG rendering, and manufacturing release audits |
| **[EasyEDA Pro](https://pro.lceda.cn/)** | `fabloom init products/my-board --eda easyeda` | `fabloom doctor --profile easyeda` | Drives the official local editor API, verifies ENET netlists and `.epro2` archives, and supports native fab workflows |

> Details: [Official Tool Setup](docs/guide.md#官方工具) · [EasyEDA Pro Integration](docs/guide.md#嘉立创-eda-专业版)

### Works With 27+ AI Coding Clients Out of the Box

One workspace setup syncs managed skills across every supported client — switch tools mid-project without losing engineering history:

`Codex` · `Claude Code` · `Cursor` · `Antigravity` · `Gemini CLI` · `VS Code / GitHub Copilot` · `Windsurf` · `Cline` · `Roo Code` · `OpenCode` · `Qwen Code` · `Trae / Trae CN` · `ZCode` · `Zed` · `Kimi Code CLI` · `Lingma` · `CodeBuddy` · `Qoder` · `Kiro` · `Augment Code` · `Amp` · `Continue` · `Devin` · `Factory Droid` · `Kilo Code` · `GitHub Copilot CLI` · `Universal Agent Skills`

> See [Multi-Client Setup](docs/guide.md#多客户端接入) for client discovery paths and multi-tool workflows.

---

## 🛠️ 13 Built-In Engineering Skills

All 13 skills are installed once and automatically dispatched by `fabloom-design` as your project moves across phases:

### Core Hardware Loop (9 Skills, Active by Default)

| Skill | Responsibility |
| --- | --- |
| `fabloom-design` | **Orchestrator**: turns natural-language specs into structured products, contracts, and cross-stage revisions |
| `fabloom-brainstorm` | **Architecture & Tradeoffs**: narrows fuzzy ideas into budgeted architectures and acceptance criteria |
| `fabloom-datasheet` | **Datasheet Grounding**: fetches/searches vendor PDFs and binds part revisions, pin tables, and page citations |
| `fabloom-electrical` | **Pinout & Electrical Audit**: verifies MCU pin muxing, boot strapping, power rails, logic levels, and protection margins |
| `fabloom-schematic` | **Schematic Engineering**: builds zoned native schematics in KiCad 10 / EasyEDA Pro and verifies layout & ERC |
| `fabloom-pcb` | **PCB Engineering**: handles placement, routing, copper pours, silkscreen hygiene, EMC/ESD, and SI/PI budgets |
| `fabloom-sourcing` | **Sourcing & Costing**: audits stock, basic vs extended libraries, MOQs, tiered pricing, and cost-down swaps |
| `fabloom-review` | **Release & Bring-Up**: audits revision diffs, visual renders, Gerber/BOM/CPL packs, and hardware lab test logs |
| `fabloom-continue` | **Handoff & Resume**: detects manual edits and stale evidence, then pinpoints the next actionable task |

### Opt-In System Modules (4 Skills, Enabled Per Product)

New products default to **hardware-only** to keep context crisp. Enable additional deliverables per product whenever needed — disabling a module preserves all existing files and test logs:

| Skill | Module | Responsibility |
| --- | --- | --- |
| `fabloom-simulation` | `simulation` | Builds and validates Ngspice power, RC, LED, and bus boundary simulations |
| `fabloom-firmware` | `firmware` | Writes, builds, and verifies embedded firmware against the pinmap contract |
| `fabloom-enclosure` | `enclosure` | Designs, generates, and checks mechanical clearances for 3D enclosures |
| `fabloom-companion` | `companion` | Develops and validates desktop, serial, or network companion software |

```sh
# Enable optional modules per product (updates product.json and scaffolds directories/contracts)
fabloom modules enable products/fan firmware
fabloom modules enable products/fan simulation
```

---

## 💰 Real Supply-Chain Costing & 🔄 Lossless Handoff

### No More "Paper BOM" Surprises
A component that costs ¥0.80 each with an MOQ of 20 costs ¥1.60 per board on paper (2 pcs/board), yet ordering 5 prototypes forces a ¥16 purchase — ¥3.20 per board in real cash.

```sh
# Compare real batch purchasing for 5 prototypes vs 100 production boards from one quote file
fabloom cost products/fan --quantity 5 --also 100 --bom-budget 35
```

Fabloom calculates **attrition, MOQs, packaging multiples, volume tiers, feeder fees, and fab/shipping overhead**, with live JLC/LCSC domestic API lookup and automated cost-down analysis. [Domestic Pricing](docs/guide.md#嘉立创国内询价) · [Cost Optimization](docs/guide.md#成本目标与降本分析)

### Safe Revisions & Offline Review Reports
Every spec, engineering contract, snapshot, verification check, and lab measurement lives inside the product directory. After manual edits in your EDA tool, run:

```sh
fabloom continue products/fan --only hardware                 # Detect changes, stale checks & next task
fabloom context products/fan --stage pcb --only hardware      # Load exact stage specs, rules & artifacts
```

Generate a self-contained offline HTML audit report with `fabloom report` to inspect designators, visual galleries, and sign-off records. [Task Handoff & Impact](docs/guide.md#任务上下文变更影响和阶段自检) · [Bring-Up & Retest](docs/guide.md#实物验收与复测)

---

## 📚 Documentation, Maintenance & Contributing

| Document | Overview |
| --- | --- |
| **[User Guide (`docs/guide.md`)](docs/guide.md)** | Windows setup, multi-client integration, KiCad / EasyEDA Pro guides, pricing, and full CLI index *(Chinese)* |
| **[Architecture (`docs/architecture.md`)](docs/architecture.md)** | Workbench structure, data flow, product directory schema, and verification pipeline *(Chinese)* |
| **[Design Audit (`docs/design-audit.md`)](docs/design-audit.md)** | Automated check coverage and human/lab verification boundaries *(Chinese)* |

### Maintenance & Source Development

- **Add more clients to an existing workspace**: `fabloom setup`
- **Upgrade managed workspace files safely**: run `fabloom update --dry-run` first, then `fabloom update` ([Maintenance Guide](docs/guide.md#日常维护))
- **Develop from source**: run `uv sync --locked` at the repository root, then `uv run fabloom --help` (skills live in `skills/`, Python core lives in `src/fabloom/`, see [Development & Testing](docs/guide.md#开发与验证))

---

<div align="center">

If **Fabloom-Plus** saves you a board spin or catches a costly BOM mistake, give it a ⭐ **Star**!<br>
Questions, bugs, or EDA feature requests? Open an issue in [GitHub Issues](https://github.com/aini123152011/Fabloom-Plus/issues).

</div>
