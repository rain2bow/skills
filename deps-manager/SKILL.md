---
name: deps-manager
description: "Meta skill for managing dependencies across all installed Claude Code skills. Scans all skills for pip, npm, apt, and system tool dependencies, detects the current environment, identifies conflicts and missing packages, generates a detailed report, and installs dependencies after user confirmation. Use when: scan deps, check dependencies, dependency check, dependency management, 依赖检查, 依赖管理, install skill deps."
---

# Dependency Manager for Claude Code Skills

A meta skill that scans all installed skills, detects their dependencies, checks the current system environment, identifies conflicts, and manages installations.

## Workflow

When the user triggers this skill, follow these steps **in order**:

### Step 1: Scan and Generate Report

Run the scanner script:

```bash
python ~/.claude/skills/deps-manager/scripts/scan_deps.py --scan --json --output deps-report.md
```

This will:
- Scan all skills in `~/.claude/skills/` for dependency declarations
- Detect the current system environment (OS, Python, Node.js, installed packages)
- Analyze dependencies for conflicts and missing packages
- Generate `deps-report.md` (human-readable report in Chinese)
- Generate `deps-report.json` (machine-readable installation plan)

### Step 2: Present Report to User

Read and present the generated `deps-report.md` to the user. Highlight:
- Total number of dependencies found
- How many are installed vs missing
- Any version conflicts or warnings
- The proposed installation commands

### Step 3: Wait for User Confirmation

**IMPORTANT**: Do NOT proceed with installation without explicit user confirmation. Ask the user to review the report and confirm they want to proceed.

### Step 4: Install (after confirmation only)

After user confirms, run:

```bash
python ~/.claude/skills/deps-manager/scripts/scan_deps.py --install --output deps-report.md
```

Or execute the installation commands from the report manually in the correct order:
1. System packages (apt) first — other packages may depend on system libraries
2. Python packages (pip) second
3. Node.js packages (npm) third

### Step 5: Verify

After installation, re-run the scan to verify everything is properly installed:

```bash
python ~/.claude/skills/deps-manager/scripts/scan_deps.py --scan --output deps-report-verify.md
```

## Dependency Types Detected

| Type | Source | Detection Method |
|------|--------|------------------|
| pip | Python packages | `pip install` commands in SKILL.md, `requirements.txt`, Python import analysis |
| npm | Node.js packages | `npm install` commands in SKILL.md, `package.json` |
| apt | System packages | `apt install` / `apt-get install` commands in SKILL.md |
| system | System tools | Known tools like libreoffice, pandoc, poppler-utils, tesseract |
| brew | macOS packages | `brew install` commands (recorded but not auto-installed on non-macOS) |

## Command Line Options

```
python scan_deps.py [options]

Options:
  --scan              Scan all skills and generate report (default)
  --install           Install missing dependencies (interactive confirmation)
  --output, -o PATH   Output path for report (default: deps-report.md)
  --skills-dir PATH   Skills directory (default: ~/.claude/skills)
  --json              Also generate JSON installation plan
```

## Cross-Dependency Awareness

The scanner understands that some pip packages require system-level dependencies:
- `pytesseract` requires `tesseract-ocr` (apt)
- `pdf2image` requires `poppler-utils` (apt)

These system dependencies are automatically included in the installation plan when the pip package is needed.
