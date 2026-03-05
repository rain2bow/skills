#!/usr/bin/env python3
"""
scan_deps.py - Meta skill dependency scanner for Claude Code skills.

Scans all installed skills, detects their dependencies (pip, npm, apt, system tools),
checks the current system environment, identifies conflicts, and generates a
markdown report. Optionally installs missing dependencies after user confirmation.

Usage:
    python scan_deps.py --scan [--output deps-report.md] [--skills-dir ~/.claude/skills]
    python scan_deps.py --install [--plan deps-report.json]
"""

import argparse
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# Force UTF-8 output on Windows to avoid GBK encoding errors
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if sys.stderr.encoding != "utf-8":
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class Dependency:
    """A single dependency requirement."""
    name: str
    version_spec: str  # e.g. ">=10.0.0", "*", "==1.2.3"
    pkg_type: str  # pip, npm, apt, system, brew, cargo, gem, other
    skills: list = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.pkg_type}:{self.name.lower()}"


@dataclass
class InstalledPkg:
    """An installed package on the system."""
    name: str
    version: str
    pkg_type: str


@dataclass
class DepStatus:
    """Merged dependency with installation status."""
    name: str
    version_spec: str
    pkg_type: str
    skills: list
    installed_version: Optional[str] = None
    status: str = "missing"  # installed, missing, outdated, conflict
    conflict_detail: str = ""


# ---------------------------------------------------------------------------
# Import-to-pip mapping for common third-party packages
# ---------------------------------------------------------------------------

IMPORT_TO_PIP = {
    "PIL": "Pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "lxml": "lxml",
    "defusedxml": "defusedxml",
    "openpyxl": "openpyxl",
    "pdfplumber": "pdfplumber",
    "pypdf": "pypdf",
    "pypdfium2": "pypdfium2",
    "pytesseract": "pytesseract",
    "pdf2image": "pdf2image",
    "pptx": "python-pptx",
    "docx": "python-docx",
    "markitdown": "markitdown",
    "numpy": "numpy",
    "pandas": "pandas",
    "imageio": "imageio",
    "imageio_ffmpeg": "imageio-ffmpeg",
}

# Standard library modules to skip
STDLIB_MODULES = {
    "os", "sys", "re", "json", "subprocess", "pathlib", "shutil", "tempfile",
    "argparse", "dataclasses", "typing", "collections", "functools", "itertools",
    "io", "math", "random", "time", "datetime", "enum", "abc", "copy",
    "hashlib", "hmac", "secrets", "base64", "binascii", "struct", "array",
    "socket", "http", "urllib", "email", "logging", "warnings", "traceback",
    "unittest", "pdb", "profile", "cProfile", "timeit", "textwrap", "string",
    "difflib", "csv", "configparser", "xml", "html", "zipfile", "tarfile",
    "gzip", "bz2", "lzma", "zlib", "threading", "multiprocessing",
    "concurrent", "asyncio", "signal", "contextlib", "inspect", "importlib",
    "pkgutil", "platform", "glob", "fnmatch", "stat", "fileinput",
    "codecs", "unicodedata", "locale", "gettext", "operator", "decimal",
    "fractions", "numbers", "heapq", "bisect", "queue", "types",
    "weakref", "pprint", "reprlib", "selectors", "mmap",
}

# Known pip packages that need system dependencies
PIP_SYSTEM_DEPS = {
    "pytesseract": {"apt": ["tesseract-ocr"], "brew": ["tesseract"]},
    "pdf2image": {"apt": ["poppler-utils"], "brew": ["poppler"]},
}

# System tool to apt/brew package mapping
SYSTEM_TOOL_PACKAGES = {
    "libreoffice": {"apt": "libreoffice", "brew": "libreoffice", "check_cmd": "libreoffice --version", "aliases": ["soffice"]},
    "pandoc": {"apt": "pandoc", "brew": "pandoc", "check_cmd": "pandoc --version"},
    "tesseract": {"apt": "tesseract-ocr", "brew": "tesseract", "check_cmd": "tesseract --version"},
    "pdftoppm": {"apt": "poppler-utils", "brew": "poppler", "check_cmd": "pdftoppm -v"},
    "pdftotext": {"apt": "poppler-utils", "brew": "poppler", "check_cmd": "pdftotext -v"},
    "pdfimages": {"apt": "poppler-utils", "brew": "poppler", "check_cmd": "pdfimages -v"},
    "gcc": {"apt": "build-essential", "brew": "gcc", "check_cmd": "gcc --version"},
}

# Tools that are installed via npm, not apt (should not appear in system tools section)
NPM_CLI_TOOLS = {
    "mmdc": "@mermaid-js/mermaid-cli",
}

# Aliases: tools that map to the same underlying package (avoid duplicates)
TOOL_ALIASES = {
    "soffice": "libreoffice",
}


# ---------------------------------------------------------------------------
# SkillScanner - Scans all skills for dependency declarations
# ---------------------------------------------------------------------------

class SkillScanner:
    """Scans skill directories for dependency declarations."""

    def __init__(self, skills_dir: Path):
        self.skills_dir = skills_dir
        self.dependencies: dict[str, Dependency] = {}  # key -> Dependency

    def scan_all(self) -> dict[str, Dependency]:
        """Scan all skill directories and return merged dependencies."""
        if not self.skills_dir.exists():
            print(f"[WARN] Skills directory not found: {self.skills_dir}")
            return self.dependencies

        for skill_dir in sorted(self.skills_dir.iterdir()):
            if not skill_dir.is_dir():
                continue
            skill_name = skill_dir.name
            # Skip empty directories and skip self (deps-manager)
            if not any(skill_dir.iterdir()):
                continue
            if skill_name == "deps-manager":
                continue

            self._scan_skill(skill_dir, skill_name)

        return self.dependencies

    def _scan_skill(self, skill_dir: Path, skill_name: str):
        """Scan a single skill for dependencies."""
        # 1. Parse SKILL.md for install commands
        skill_md = skill_dir / "SKILL.md"
        if skill_md.exists():
            self._parse_skill_md(skill_md, skill_name)

        # 2. Parse requirements.txt
        req_txt = skill_dir / "requirements.txt"
        if req_txt.exists():
            self._parse_requirements_txt(req_txt, skill_name)

        # 3. Parse package.json
        pkg_json = skill_dir / "package.json"
        if pkg_json.exists():
            self._parse_package_json(pkg_json, skill_name)

        # 4. Scan Python imports in scripts/
        scripts_dir = skill_dir / "scripts"
        if scripts_dir.exists():
            self._scan_python_imports(scripts_dir, skill_name)

        # 5. Check additional md files
        for md_file in skill_dir.glob("**/*.md"):
            if md_file.name != "SKILL.md":
                self._parse_md_for_deps(md_file, skill_name)

    def _add_dep(self, name: str, version_spec: str, pkg_type: str, skill_name: str):
        """Add or merge a dependency."""
        name = name.strip()
        if not name:
            return
        key = f"{pkg_type}:{name.lower()}"
        if key in self.dependencies:
            dep = self.dependencies[key]
            if skill_name not in dep.skills:
                dep.skills.append(skill_name)
            # Merge version specs - keep the more specific one
            if dep.version_spec == "*" and version_spec != "*":
                dep.version_spec = version_spec
            elif version_spec != "*" and version_spec != dep.version_spec:
                # Potential conflict - store both
                if dep.version_spec and version_spec:
                    dep.version_spec = f"{dep.version_spec}, {version_spec}"
        else:
            self.dependencies[key] = Dependency(
                name=name,
                version_spec=version_spec,
                pkg_type=pkg_type,
                skills=[skill_name],
            )

    def _parse_skill_md(self, path: Path, skill_name: str):
        """Parse SKILL.md for pip/npm/apt install commands."""
        content = path.read_text(encoding="utf-8", errors="ignore")

        # pip install patterns
        for m in re.finditer(
            r'pip\s+install\s+(?:-[^\s]*\s+)*["\']?([a-zA-Z0-9_\-\[\]]+(?:[><=!~]+[^\s"\'`,]+)?)["\']?',
            content,
        ):
            raw = m.group(1)
            name, ver = self._split_pkg_version(raw)
            self._add_dep(name, ver, "pip", skill_name)

        # npm install patterns
        for m in re.finditer(
            r'npm\s+install\s+(?:-[^\s]*\s+)*([a-zA-Z0-9@/_\-]+(?:@[^\s]+)?)',
            content,
        ):
            raw = m.group(1)
            if raw.startswith("-"):
                continue
            if "@" in raw and not raw.startswith("@"):
                parts = raw.rsplit("@", 1)
                name, ver = parts[0], parts[1]
            elif raw.startswith("@"):
                # scoped package like @mermaid-js/mermaid-cli
                if raw.count("@") > 1:
                    idx = raw.rindex("@")
                    name, ver = raw[:idx], raw[idx+1:]
                else:
                    name, ver = raw, "*"
            else:
                name, ver = raw, "*"
            self._add_dep(name, ver, "npm", skill_name)

        # apt / apt-get install patterns
        for m in re.finditer(
            r'(?:apt|apt-get)\s+install\s+(?:-[^\s]*\s+)*([a-zA-Z0-9_\-\.]+)',
            content,
        ):
            self._add_dep(m.group(1), "*", "apt", skill_name)

        # brew install patterns
        for m in re.finditer(
            r'brew\s+install\s+(?:--cask\s+)?([a-zA-Z0-9_\-]+)',
            content,
        ):
            self._add_dep(m.group(1), "*", "brew", skill_name)

        # System tool references - detect mentions of known tools
        content_lower = content.lower()

        # Check for npm CLI tools (like mmdc -> @mermaid-js/mermaid-cli)
        for tool_name, npm_pkg in NPM_CLI_TOOLS.items():
            if tool_name in content_lower:
                patterns = [
                    rf'\b{tool_name}\b.*(?:install|require|need|depend)',
                    rf'(?:install|require|need|depend).*\b{tool_name}\b',
                    rf'`{tool_name}`',
                    rf'\b{tool_name}\s+--',
                    rf'\b{tool_name}\s+-',
                ]
                for pat in patterns:
                    if re.search(pat, content, re.IGNORECASE):
                        self._add_dep(npm_pkg, "*", "npm", skill_name)
                        break

        # Check for system tools (apt-installable)
        for tool_name, info in SYSTEM_TOOL_PACKAGES.items():
            # Also check aliases (e.g., soffice -> libreoffice)
            names_to_check = [tool_name] + info.get("aliases", [])
            found = False
            for name in names_to_check:
                if name in content_lower:
                    patterns = [
                        rf'\b{name}\b.*(?:install|require|need|depend)',
                        rf'(?:install|require|need|depend).*\b{name}\b',
                        rf'`{name}`',
                        rf'\b{name}\s+--',
                    ]
                    for pat in patterns:
                        if re.search(pat, content, re.IGNORECASE):
                            # Use the canonical tool name (resolve aliases)
                            canonical = TOOL_ALIASES.get(name, tool_name)
                            self._add_dep(canonical, "*", "system", skill_name)
                            found = True
                            break
                if found:
                    break

    def _parse_requirements_txt(self, path: Path, skill_name: str):
        """Parse requirements.txt file."""
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            name, ver = self._split_pkg_version(line)
            self._add_dep(name, ver, "pip", skill_name)

    def _parse_package_json(self, path: Path, skill_name: str):
        """Parse package.json for dependencies."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for section in ("dependencies", "devDependencies"):
                for pkg, ver in data.get(section, {}).items():
                    self._add_dep(pkg, ver, "npm", skill_name)
        except (json.JSONDecodeError, KeyError):
            pass

    def _scan_python_imports(self, scripts_dir: Path, skill_name: str):
        """Scan Python files for import statements to infer pip dependencies."""
        # Build set of all local module names (dirs and files at ALL levels under scripts/)
        local_modules = set()
        for item in scripts_dir.rglob("*"):
            if item.is_dir():
                local_modules.add(item.name)
            elif item.suffix == ".py":
                local_modules.add(item.stem)

        for py_file in scripts_dir.rglob("*.py"):
            try:
                content = py_file.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue

            for line in content.splitlines():
                line = line.strip()
                module = None
                if line.startswith("import "):
                    # import foo / import foo.bar
                    m = re.match(r"import\s+([a-zA-Z_][a-zA-Z0-9_]*)", line)
                    if m:
                        module = m.group(1)
                elif line.startswith("from "):
                    # from foo import bar / from foo.bar import baz
                    m = re.match(r"from\s+([a-zA-Z_][a-zA-Z0-9_]*)", line)
                    if m:
                        module = m.group(1)

                if module and module not in STDLIB_MODULES:
                    # Skip relative imports and local modules
                    if module.startswith(".") or module.startswith("_"):
                        continue
                    # Check if it's a local module (directory, file, or subpackage)
                    if module in local_modules:
                        continue

                    pip_name = IMPORT_TO_PIP.get(module, module)
                    self._add_dep(pip_name, "*", "pip", skill_name)

    def _parse_md_for_deps(self, path: Path, skill_name: str):
        """Parse additional markdown files for dependency commands."""
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return

        # Only look for explicit install commands
        for m in re.finditer(
            r'pip\s+install\s+(?:-[^\s]*\s+)*["\']?([a-zA-Z0-9_\-\[\]]+(?:[><=!~]+[^\s"\'`,]+)?)["\']?',
            content,
        ):
            raw = m.group(1)
            name, ver = self._split_pkg_version(raw)
            self._add_dep(name, ver, "pip", skill_name)

    @staticmethod
    def _split_pkg_version(raw: str) -> tuple[str, str]:
        """Split 'package>=1.0.0' into ('package', '>=1.0.0')."""
        m = re.match(r"([a-zA-Z0-9_\-\[\]\.]+)(.*)", raw)
        if m:
            name = m.group(1).strip()
            ver = m.group(2).strip() or "*"
            return name, ver
        return raw, "*"


# ---------------------------------------------------------------------------
# EnvDetector - Detects current system environment
# ---------------------------------------------------------------------------

class EnvDetector:
    """Detects current system environment."""

    def __init__(self):
        self.info: dict = {}
        self.installed_pip: dict[str, str] = {}  # lowercase name -> version
        self.installed_npm: dict[str, str] = {}
        self.installed_apt: set[str] = set()
        self.available_tools: dict[str, bool] = {}

    def detect_all(self):
        """Run all detection steps."""
        self._detect_os()
        self._detect_python()
        self._detect_node()
        self._detect_pkg_manager()
        self._detect_pip_packages()
        self._detect_npm_packages()
        self._detect_apt_packages()
        self._detect_system_tools()

    def _detect_os(self):
        self.info["os"] = platform.system()
        self.info["os_version"] = platform.version()
        self.info["os_release"] = platform.release()
        self.info["machine"] = platform.machine()

        # WSL detection
        self.info["is_wsl"] = False
        if platform.system() == "Linux":
            try:
                with open("/proc/version", "r") as f:
                    if "microsoft" in f.read().lower():
                        self.info["is_wsl"] = True
            except FileNotFoundError:
                pass

        # Linux distro
        if platform.system() == "Linux":
            try:
                result = subprocess.run(
                    ["lsb_release", "-d", "-s"],
                    capture_output=True, text=True, timeout=5,
                )
                if result.returncode == 0:
                    self.info["distro"] = result.stdout.strip()
            except (FileNotFoundError, subprocess.TimeoutExpired):
                # Try /etc/os-release
                try:
                    with open("/etc/os-release") as f:
                        for line in f:
                            if line.startswith("PRETTY_NAME="):
                                self.info["distro"] = line.split("=", 1)[1].strip().strip('"')
                                break
                except FileNotFoundError:
                    pass

    def _detect_python(self):
        self.info["python_version"] = platform.python_version()
        self.info["python_path"] = sys.executable

    def _detect_node(self):
        try:
            result = subprocess.run(
                ["node", "--version"], capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                self.info["node_version"] = result.stdout.strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            self.info["node_version"] = None

        npm_cmd = "npm.cmd" if platform.system() == "Windows" else "npm"
        try:
            result = subprocess.run(
                [npm_cmd, "--version"], capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                self.info["npm_version"] = result.stdout.strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            self.info["npm_version"] = None

    def _detect_pkg_manager(self):
        managers = []
        for mgr in ["apt", "apt-get", "brew", "choco", "winget", "dnf", "yum", "pacman"]:
            if shutil.which(mgr):
                managers.append(mgr)
        self.info["pkg_managers"] = managers

    def _detect_pip_packages(self):
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "list", "--format=json"],
                capture_output=True, text=True, timeout=30,
            )
            if result.returncode == 0:
                for pkg in json.loads(result.stdout):
                    self.installed_pip[pkg["name"].lower()] = pkg["version"]
        except (subprocess.TimeoutExpired, json.JSONDecodeError, KeyError):
            pass

    def _detect_npm_packages(self):
        # On Windows, npm might need to be called as 'npm.cmd'
        npm_cmd = "npm.cmd" if platform.system() == "Windows" else "npm"
        try:
            result = subprocess.run(
                [npm_cmd, "list", "-g", "--json", "--depth=0"],
                capture_output=True, text=True, timeout=15,
            )
            if result.returncode == 0 or result.stdout:
                data = json.loads(result.stdout)
                for pkg, info in data.get("dependencies", {}).items():
                    ver = info.get("version", "unknown") if isinstance(info, dict) else "unknown"
                    self.installed_npm[pkg.lower()] = ver
        except (FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass

    def _detect_apt_packages(self):
        if not shutil.which("dpkg"):
            return
        try:
            result = subprocess.run(
                ["dpkg", "--get-selections"],
                capture_output=True, text=True, timeout=15,
            )
            if result.returncode == 0:
                for line in result.stdout.splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[1] == "install":
                        self.installed_apt.add(parts[0].split(":")[0])
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    def _detect_system_tools(self):
        for tool_name, info in SYSTEM_TOOL_PACKAGES.items():
            cmd = info.get("check_cmd", f"{tool_name} --version")
            exe = cmd.split()[0]
            available = shutil.which(exe) is not None
            # Also check aliases
            if not available:
                for alias in info.get("aliases", []):
                    if shutil.which(alias):
                        available = True
                        break
            self.available_tools[tool_name] = available

        # Also check npm CLI tools
        for tool_name, npm_pkg in NPM_CLI_TOOLS.items():
            self.available_tools[tool_name] = shutil.which(tool_name) is not None


# ---------------------------------------------------------------------------
# DependencyResolver - Merge, deduplicate, and detect conflicts
# ---------------------------------------------------------------------------

class DependencyResolver:
    """Resolves dependencies against installed packages, detects conflicts."""

    def __init__(
        self,
        deps: dict[str, Dependency],
        env: EnvDetector,
    ):
        self.deps = deps
        self.env = env
        self.statuses: list[DepStatus] = []
        self.conflicts: list[str] = []
        self.warnings: list[str] = []

    def resolve(self) -> list[DepStatus]:
        """Resolve all dependencies."""
        for key, dep in sorted(self.deps.items(), key=lambda x: (x[1].pkg_type, x[1].name.lower())):
            status = self._check_dep(dep)
            self.statuses.append(status)

        # Check cross-dependencies (pip packages needing system tools)
        self._check_cross_deps()

        return self.statuses

    def _check_dep(self, dep: Dependency) -> DepStatus:
        """Check a single dependency against installed packages."""
        ds = DepStatus(
            name=dep.name,
            version_spec=dep.version_spec,
            pkg_type=dep.pkg_type,
            skills=dep.skills[:],
        )

        if dep.pkg_type == "pip":
            lookup = dep.name.lower().replace("-", "-")
            # Try exact match, then normalized
            for candidate in [dep.name.lower(), dep.name.lower().replace("-", "_"), dep.name.lower().replace("_", "-")]:
                if candidate in self.env.installed_pip:
                    ds.installed_version = self.env.installed_pip[candidate]
                    ds.status = "installed"
                    break
            # Also check with extras stripped: markitdown[pptx] -> markitdown
            base_name = re.sub(r"\[.*\]", "", dep.name).lower()
            if ds.status == "missing":
                for candidate in [base_name, base_name.replace("-", "_"), base_name.replace("_", "-")]:
                    if candidate in self.env.installed_pip:
                        ds.installed_version = self.env.installed_pip[candidate]
                        ds.status = "installed"
                        break

            # Version conflict detection
            if ds.status == "installed" and dep.version_spec != "*":
                if "," in dep.version_spec:
                    # Multiple version specs from different skills
                    self.conflicts.append(
                        f"`{dep.name}`: 多个 skill 要求不同版本 — {dep.version_spec} (skills: {', '.join(dep.skills)})"
                    )
                    ds.status = "conflict"
                    ds.conflict_detail = dep.version_spec

        elif dep.pkg_type == "npm":
            lookup = dep.name.lower()
            if lookup in self.env.installed_npm:
                ds.installed_version = self.env.installed_npm[lookup]
                ds.status = "installed"

        elif dep.pkg_type == "apt":
            if dep.name in self.env.installed_apt:
                ds.status = "installed"
                ds.installed_version = "installed"

        elif dep.pkg_type == "system":
            if self.env.available_tools.get(dep.name, False):
                ds.status = "installed"
                ds.installed_version = "available"
            else:
                ds.status = "missing"

        elif dep.pkg_type == "brew":
            # On non-macOS, check if there's an apt equivalent
            if platform.system() != "Darwin":
                tool_info = SYSTEM_TOOL_PACKAGES.get(dep.name, {})
                apt_pkg = tool_info.get("apt")
                if apt_pkg and apt_pkg in self.env.installed_apt:
                    ds.status = "installed"
                    ds.installed_version = "installed (apt)"
                elif self.env.available_tools.get(dep.name, False):
                    ds.status = "installed"
                    ds.installed_version = "available"

        return ds

    def _check_cross_deps(self):
        """Check if pip packages have required system dependencies."""
        pip_deps = {d.name.lower(): d for d in self.statuses if d.pkg_type == "pip"}
        for pip_name, sys_deps in PIP_SYSTEM_DEPS.items():
            if pip_name.lower() in pip_deps:
                apt_deps = sys_deps.get("apt", [])
                for apt_pkg in apt_deps:
                    if apt_pkg not in self.env.installed_apt:
                        tool_available = False
                        for tool_name, info in SYSTEM_TOOL_PACKAGES.items():
                            if info.get("apt") == apt_pkg and self.env.available_tools.get(tool_name):
                                tool_available = True
                                break
                        if not tool_available:
                            self.warnings.append(
                                f"`{pip_name}` (pip) 需要系统包 `{apt_pkg}`，但该包未安装。"
                                f"需先通过 apt 安装: `sudo apt install {apt_pkg}`"
                            )


# ---------------------------------------------------------------------------
# ReportGenerator - Generates markdown report (in Chinese)
# ---------------------------------------------------------------------------

class ReportGenerator:
    """Generates a markdown dependency report."""

    def __init__(
        self,
        env: EnvDetector,
        statuses: list[DepStatus],
        conflicts: list[str],
        warnings: list[str],
    ):
        self.env = env
        self.statuses = statuses
        self.conflicts = conflicts
        self.warnings = warnings

    def generate(self) -> str:
        """Generate full markdown report."""
        lines = []
        lines.append("# Skills 依赖分析报告\n")
        lines.append(f"> 生成时间: {self._now()}\n")

        # System environment section
        lines.append("## 系统环境\n")
        info = self.env.info
        os_str = f"{info.get('os', '?')} {info.get('os_release', '')}"
        if info.get("is_wsl"):
            os_str += " (WSL)"
        if info.get("distro"):
            os_str += f" — {info['distro']}"
        lines.append(f"- **操作系统**: {os_str}")
        lines.append(f"- **架构**: {info.get('machine', '?')}")
        lines.append(f"- **Python**: {info.get('python_version', '?')} (`{info.get('python_path', '?')}`)")
        node_ver = info.get("node_version") or "未安装"
        npm_ver = info.get("npm_version") or "未安装"
        lines.append(f"- **Node.js**: {node_ver}")
        lines.append(f"- **npm**: {npm_ver}")
        lines.append(f"- **包管理器**: {', '.join(info.get('pkg_managers', ['无']))}")
        lines.append("")

        # Summary stats
        total = len(self.statuses)
        installed = sum(1 for s in self.statuses if s.status == "installed")
        missing = sum(1 for s in self.statuses if s.status == "missing")
        conflict = sum(1 for s in self.statuses if s.status == "conflict")
        lines.append("## 概览\n")
        lines.append(f"| 指标 | 数量 |")
        lines.append(f"|------|------|")
        lines.append(f"| 依赖总数 | {total} |")
        lines.append(f"| 已安装 | {installed} |")
        lines.append(f"| 未安装 | {missing} |")
        lines.append(f"| 存在冲突 | {conflict} |")
        lines.append("")

        # Per-type sections
        self._section(lines, "pip", "Python 包 (pip)")
        self._section(lines, "npm", "Node.js 包 (npm global)")
        self._section(lines, "apt", "系统包 (apt)")
        self._section(lines, "system", "系统工具")
        self._section(lines, "brew", "Brew 包 (仅记录)")

        # Conflicts and warnings
        if self.conflicts or self.warnings:
            lines.append("## ⚠️ 冲突与警告\n")
            for c in self.conflicts:
                lines.append(f"- **冲突**: {c}")
            for w in self.warnings:
                lines.append(f"- **警告**: {w}")
            lines.append("")

        # Installation plan
        lines.append("## 📋 安装计划\n")
        missing_deps = [s for s in self.statuses if s.status == "missing"]
        if not missing_deps:
            lines.append("所有依赖均已安装，无需操作。\n")
        else:
            # Group by type
            apt_missing = [s for s in missing_deps if s.pkg_type in ("apt", "system")]
            pip_missing = [s for s in missing_deps if s.pkg_type == "pip"]
            npm_missing = [s for s in missing_deps if s.pkg_type == "npm"]
            brew_missing = [s for s in missing_deps if s.pkg_type == "brew"]

            if apt_missing:
                lines.append("### 1. 系统包 (优先安装)\n")
                apt_names = set()
                for s in apt_missing:
                    if s.pkg_type == "system":
                        info = SYSTEM_TOOL_PACKAGES.get(s.name, {})
                        apt_name = info.get("apt", s.name)
                        apt_names.add(apt_name)
                    else:
                        apt_names.add(s.name)
                lines.append("```bash")
                lines.append(f"sudo apt update && sudo apt install -y {' '.join(sorted(apt_names))}")
                lines.append("```\n")

            # Also check pip packages that need system deps
            extra_apt = set()
            for s in pip_missing:
                sys_deps = PIP_SYSTEM_DEPS.get(s.name.lower(), {})
                for pkg in sys_deps.get("apt", []):
                    if pkg not in self.env.installed_apt:
                        extra_apt.add(pkg)
            if extra_apt:
                lines.append("### 1.5 Python 包所需的系统依赖\n")
                lines.append("```bash")
                lines.append(f"sudo apt install -y {' '.join(sorted(extra_apt))}")
                lines.append("```\n")

            if pip_missing:
                lines.append("### 2. Python 包\n")
                pip_specs = []
                for s in pip_missing:
                    if s.version_spec and s.version_spec != "*":
                        pip_specs.append(f'"{s.name}{s.version_spec}"')
                    else:
                        pip_specs.append(s.name)
                lines.append("```bash")
                lines.append(f"pip install {' '.join(pip_specs)}")
                lines.append("```\n")

            if npm_missing:
                lines.append("### 3. Node.js 全局包\n")
                npm_names = [s.name for s in npm_missing]
                lines.append("```bash")
                lines.append(f"npm install -g {' '.join(npm_names)}")
                lines.append("```\n")

            if brew_missing and platform.system() == "Darwin":
                lines.append("### 4. Brew 包\n")
                brew_names = [s.name for s in brew_missing]
                lines.append("```bash")
                lines.append(f"brew install {' '.join(brew_names)}")
                lines.append("```\n")

        return "\n".join(lines)

    def _section(self, lines: list, pkg_type: str, title: str):
        """Generate a section for a specific package type."""
        items = [s for s in self.statuses if s.pkg_type == pkg_type]
        if not items:
            return

        lines.append(f"### {title}\n")
        lines.append("| 包名 | 需求版本 | 当前版本 | 状态 | 使用的 Skills |")
        lines.append("|------|----------|----------|------|---------------|")
        for s in sorted(items, key=lambda x: x.name.lower()):
            status_icon = {
                "installed": "✅ 已安装",
                "missing": "❌ 未安装",
                "outdated": "⬆️ 需升级",
                "conflict": "⚠️ 冲突",
            }.get(s.status, s.status)
            ver = s.installed_version or "-"
            skills = ", ".join(s.skills)
            lines.append(f"| `{s.name}` | {s.version_spec} | {ver} | {status_icon} | {skills} |")
        lines.append("")

    @staticmethod
    def _now() -> str:
        from datetime import datetime
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# Installer - Executes installation commands
# ---------------------------------------------------------------------------

class Installer:
    """Executes installation based on the resolved plan."""

    def __init__(self, statuses: list[DepStatus], env: EnvDetector):
        self.statuses = statuses
        self.env = env

    def get_install_commands(self) -> list[dict]:
        """Generate install commands grouped by type."""
        missing = [s for s in self.statuses if s.status == "missing"]
        commands = []

        # 1. System packages (apt)
        apt_pkgs = set()
        for s in missing:
            if s.pkg_type == "system":
                info = SYSTEM_TOOL_PACKAGES.get(s.name, {})
                apt_pkg = info.get("apt", s.name)
                apt_pkgs.add(apt_pkg)
            elif s.pkg_type == "apt":
                apt_pkgs.add(s.name)

        # Add system deps for pip packages
        for s in missing:
            if s.pkg_type == "pip":
                sys_deps = PIP_SYSTEM_DEPS.get(s.name.lower(), {})
                for pkg in sys_deps.get("apt", []):
                    apt_pkgs.add(pkg)

        if apt_pkgs:
            commands.append({
                "type": "apt",
                "cmd": f"sudo apt update && sudo apt install -y {' '.join(sorted(apt_pkgs))}",
                "packages": sorted(apt_pkgs),
            })

        # 2. pip packages
        pip_specs = []
        for s in missing:
            if s.pkg_type == "pip":
                if s.version_spec and s.version_spec != "*":
                    pip_specs.append(f"{s.name}{s.version_spec}")
                else:
                    pip_specs.append(s.name)
        if pip_specs:
            commands.append({
                "type": "pip",
                "cmd": f"pip install {' '.join(pip_specs)}",
                "packages": pip_specs,
            })

        # 3. npm packages
        npm_pkgs = [s.name for s in missing if s.pkg_type == "npm"]
        if npm_pkgs:
            commands.append({
                "type": "npm",
                "cmd": f"npm install -g {' '.join(npm_pkgs)}",
                "packages": npm_pkgs,
            })

        return commands

    def install(self, commands: list[dict]) -> list[dict]:
        """Execute install commands and return results."""
        results = []
        for cmd_info in commands:
            print(f"\n[{cmd_info['type'].upper()}] 执行: {cmd_info['cmd']}")
            try:
                result = subprocess.run(
                    cmd_info["cmd"],
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                results.append({
                    "type": cmd_info["type"],
                    "cmd": cmd_info["cmd"],
                    "success": result.returncode == 0,
                    "stdout": result.stdout[-500:] if result.stdout else "",
                    "stderr": result.stderr[-500:] if result.stderr else "",
                })
                if result.returncode == 0:
                    print(f"  ✅ 成功")
                else:
                    print(f"  ❌ 失败 (exit code {result.returncode})")
                    if result.stderr:
                        print(f"  stderr: {result.stderr[-200:]}")
            except subprocess.TimeoutExpired:
                results.append({
                    "type": cmd_info["type"],
                    "cmd": cmd_info["cmd"],
                    "success": False,
                    "stdout": "",
                    "stderr": "Timeout after 300s",
                })
                print(f"  ❌ 超时")
        return results


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Scan Claude Code skills for dependencies and manage installations."
    )
    parser.add_argument(
        "--scan", action="store_true",
        help="Scan all skills and generate a dependency report.",
    )
    parser.add_argument(
        "--install", action="store_true",
        help="Install missing dependencies (run --scan first to see what will be installed).",
    )
    parser.add_argument(
        "--output", "-o", type=str, default="deps-report.md",
        help="Output path for the markdown report (default: deps-report.md).",
    )
    parser.add_argument(
        "--skills-dir", type=str, default=None,
        help="Path to skills directory (default: ~/.claude/skills).",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="Also output a JSON plan file for installation.",
    )
    args = parser.parse_args()

    # Determine skills directory
    if args.skills_dir:
        skills_dir = Path(args.skills_dir)
    else:
        skills_dir = Path.home() / ".claude" / "skills"

    if not args.scan and not args.install:
        args.scan = True

    # --- Scan ---
    if args.scan or args.install:
        print(f"🔍 扫描 skills 目录: {skills_dir}")
        scanner = SkillScanner(skills_dir)
        deps = scanner.scan_all()
        print(f"   发现 {len(deps)} 个依赖声明")

        print("🖥️  检测系统环境...")
        env = EnvDetector()
        env.detect_all()
        print(f"   OS: {env.info.get('os')} | Python: {env.info.get('python_version')} | Node: {env.info.get('node_version', 'N/A')}")

        print("🔄 分析依赖状态...")
        resolver = DependencyResolver(deps, env)
        statuses = resolver.resolve()

        installed_count = sum(1 for s in statuses if s.status == "installed")
        missing_count = sum(1 for s in statuses if s.status == "missing")
        conflict_count = sum(1 for s in statuses if s.status == "conflict")
        print(f"   ✅ 已安装: {installed_count} | ❌ 未安装: {missing_count} | ⚠️ 冲突: {conflict_count}")

        # Generate report
        gen = ReportGenerator(env, statuses, resolver.conflicts, resolver.warnings)
        report = gen.generate()

        output_path = Path(args.output)
        output_path.write_text(report, encoding="utf-8")
        print(f"\n📄 报告已生成: {output_path.resolve()}")

        # JSON plan
        if args.json or args.install:
            installer = Installer(statuses, env)
            commands = installer.get_install_commands()
            plan_path = output_path.with_suffix(".json")
            plan_data = {
                "commands": commands,
                "missing_count": missing_count,
                "conflict_count": conflict_count,
            }
            plan_path.write_text(json.dumps(plan_data, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"📋 安装计划已生成: {plan_path.resolve()}")

    # --- Install ---
    if args.install:
        plan_path = Path(args.output).with_suffix(".json")
        if not plan_path.exists():
            print("❌ 未找到安装计划文件，请先运行 --scan")
            sys.exit(1)

        plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
        commands = plan_data["commands"]

        if not commands:
            print("\n✅ 所有依赖均已安装，无需操作。")
            return

        print("\n" + "=" * 60)
        print("📦 即将执行以下安装命令:")
        print("=" * 60)
        for cmd_info in commands:
            print(f"  [{cmd_info['type'].upper()}] {cmd_info['cmd']}")
        print("=" * 60)

        confirm = input("\n确认执行安装? (y/N): ").strip().lower()
        if confirm != "y":
            print("已取消安装。")
            return

        installer = Installer(statuses, env)
        results = installer.install(commands)

        # Summary
        print("\n" + "=" * 60)
        print("📊 安装结果:")
        print("=" * 60)
        for r in results:
            icon = "✅" if r["success"] else "❌"
            print(f"  {icon} [{r['type'].upper()}] {r['cmd'][:80]}")

        success = all(r["success"] for r in results)
        if success:
            print("\n✅ 所有安装命令执行成功！")
        else:
            print("\n⚠️ 部分安装命令执行失败，请检查上方输出。")


if __name__ == "__main__":
    main()
