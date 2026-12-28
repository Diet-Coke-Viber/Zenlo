<#
.SYNOPSIS
  Builds ZENLO desktop: Zenlo.exe (Tauri shell + React UI, embedded) plus
  zenlo-engine.exe (the frozen Python engine sidecar), staged portably in
  desktop\release\Zenlo\, and an NSIS installer (Zenlo-Setup.exe) from the
  Tauri bundle (config: bundle.active in tauri.conf.json).

.NOTES
  Run from anywhere:  powershell -ExecutionPolicy Bypass -File .\desktop\build.ps1
  PyInstaller is a build-only tool installed into the repo .venv; it is not a
  runtime dependency of the zenlo package.
#>
$ErrorActionPreference = "Stop"
$desktop = $PSScriptRoot
$repo = Split-Path $desktop -Parent
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Repo .venv not found at $python" }

Write-Host "==> [1/4] Engine sidecar (PyInstaller, build-only)"
& $python -m pip install --quiet pyinstaller
$engineOut = Join-Path $desktop "build\engine"
# tree_sitter_go/java/rust are imported dynamically in tree_languages.py
# (__import__ on a computed name), which PyInstaller's analyzer cannot see.
# Without these hidden imports the frozen engine has no Go/Java/Rust parser
# and rescanning projects with those files fails with ModuleNotFoundError.
& $python -m PyInstaller --onefile --noconfirm --clean `
    --name zenlo-engine `
    --hidden-import tree_sitter_rust `
    --hidden-import tree_sitter_go `
    --hidden-import tree_sitter_java `
    --distpath $engineOut `
    --workpath (Join-Path $desktop "build\pyi-work") `
    --specpath (Join-Path $desktop "build") `
    --paths (Join-Path $repo "src") `
    (Join-Path $repo "src\zenlo\__main__.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller engine build failed" }

Write-Host "==> [2/4] Frontend + Tauri shell + NSIS bundle"
if (-not (Test-Path (Join-Path $desktop "node_modules"))) {
    npm --prefix $desktop install
}
# Remove stale installers first: the staging step below must only ever see
# the installer this build just produced (a leftover older version used to win).
$bundleDir = Join-Path $desktop "src-tauri\target\release\bundle\nsis"
if (Test-Path $bundleDir) {
    Get-ChildItem (Join-Path $bundleDir "*.exe") -ErrorAction SilentlyContinue |
        Remove-Item -Force
}
# Privacy: Rust embeds the build machine's absolute source paths in the binary
# (panic locations, macro expansions). Remap the user profile to a neutral
# prefix so the shipped Zenlo.exe mentions no local directory. Generic (uses
# $env:USERPROFILE), not a hardcoded personal path.
$previousRustFlags = $env:RUSTFLAGS
$env:RUSTFLAGS = (@($previousRustFlags, "--remap-path-prefix=$env:USERPROFILE=build") |
    Where-Object { $_ }) -join " "
try {
    npm --prefix $desktop run tauri -- build
}
finally {
    $env:RUSTFLAGS = $previousRustFlags
}
if ($LASTEXITCODE -ne 0) { throw "Tauri build failed" }

Write-Host "==> [3/4] Stage portable folder"
$stage = Join-Path $desktop "release\Zenlo"
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Copy-Item -Force (Join-Path $desktop "src-tauri\target\release\zenlo-desktop.exe") `
    (Join-Path $stage "Zenlo.exe")
Copy-Item -Force (Join-Path $engineOut "zenlo-engine.exe") `
    (Join-Path $stage "zenlo-engine.exe")
$installer = Get-ChildItem (Join-Path $desktop "src-tauri\target\release\bundle\nsis\*.exe") -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if ($installer) {
    Copy-Item -Force $installer.FullName (Join-Path $stage "Zenlo-Setup.exe")
    Write-Host "    Installer staged: Zenlo-Setup.exe"
}

# Frozen-engine smoke check: init+scan a tiny Rust/Go/Java project with the
# STAGED engine. Fails the build if a grammar module is missing from the
# bundle (the D-053 failure mode), instead of failing at a user's rescan.
Write-Host "    Smoke-checking frozen engine (rs/go/java)..."
$smoke = Join-Path $env:TEMP ("zenlo-engine-smoke-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $smoke | Out-Null
try {
    Set-Content -Path (Join-Path $smoke "a.rs") -Value "fn main() {}" -Encoding utf8
    Set-Content -Path (Join-Path $smoke "a.go") -Value "package main`nfunc main() {}" -Encoding utf8
    Set-Content -Path (Join-Path $smoke "A.java") -Value "class A { void run() {} }" -Encoding utf8
    $engineExe = Join-Path $stage "zenlo-engine.exe"
    & $engineExe init $smoke --name smoke | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "smoke init failed (exit $LASTEXITCODE)" }
    & $engineExe scan $smoke | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "frozen engine failed the polyglot smoke scan (exit $LASTEXITCODE); check hidden imports in build.ps1" }
    Write-Host "    Frozen-engine polyglot smoke check passed."
}
finally {
    Remove-Item $smoke -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "==> [4/4] Done. Portable folder ready at:"
Write-Host "    $stage"
Write-Host "    Double-click Zenlo.exe there. (Zip packaging is a separate step.)"
