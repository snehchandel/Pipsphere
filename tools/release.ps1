# Makes a Pipsphere release ready for YOU to publish (ADR-056): build -> sign -> DRAFT release on GitHub.
#   1. builds Pipsphere.exe + the installer (tools\build_exe.ps1, incl. its smoke test)
#   2. signs build\app\PIP-update.json with the release key (tools\sign_release.py: PIP_RELEASE_KEY or the
#      credential store; the private key is never in the repository)
#   3. creates a DRAFT GitHub release v<version> with the installer + manifest (gh CLI). Drafts are invisible to
#      installed copies: they only see the newest PUBLISHED release.
# It never pushes and never publishes. Push the commit yourself first; publish yourself after looking at the draft:
#   gh release edit v<version> --draft=false
#
# Usage (repo root):
#   powershell -ExecutionPolicy Bypass -File tools\release.ps1 -NotesFile notes.md [-SkipBuild] [-DryRun] [-Repo owner/name]
#   -DryRun: build + sign only, show the gh command instead of running it.
#
# macOS (written for the Mac port, ADR-060): on the Mac, after tools/build_mac.sh made Pipsphere-<version>.dmg and its copy
# PIP-<version>.dmg (the name 1.4 accepts; signed and notarized), add both to the same draft - the manifest is signed again with both platforms:
#   gh release download v<version> -p PIP-update.json -D build/app
#   PIP_RELEASE_KEY=<key file> python tools/sign_release.py sign --version <version> --repo <owner/name> \
#       --merge build/app/PIP-update.json --asset macos=build/app/PIP-<version>.dmg --out build/app/PIP-update.json
#   gh release upload v<version> build/app/Pipsphere-<version>.dmg build/app/PIP-<version>.dmg build/app/PIP-update.json --clobber
param([Parameter(Mandatory = $true)][string]$NotesFile, [switch]$SkipBuild, [switch]$DryRun, [string]$Repo = "")
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $NotesFile)) { throw "Release notes not found: $NotesFile" }
$NotesFile = (Resolve-Path $NotesFile).Path

$version = (Select-String -Path (Join-Path $root "host\pyproject.toml") -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
$fwMatch = Select-String -Path (Join-Path $root "firmware\CMakeLists.txt") -Pattern 'PROJECT_VER\s+"([^"]+)"'
$firmware = if ($fwMatch) { $fwMatch.Matches[0].Groups[1].Value } else { "" }
if (-not $Repo) {
    $url = (git -C $root remote get-url origin)
    if ($url -match 'github\.com[:/]([^/]+/[^/.]+?)(\.git)?$') { $Repo = $Matches[1] } else { throw "Pass -Repo owner/name" }
}
$tag = "v$version"
Write-Host "Pipsphere $version (firmware $firmware) -> $Repo $tag"

# The draft points at the commit being released: it must already be on GitHub (push it yourself)
$head = (git -C $root rev-parse HEAD).Trim()
$onRemote = git -C $root branch -r --contains $head 2>$null
if (-not $DryRun -and -not $onRemote) { throw "HEAD ($head) is not on any remote branch. Push it yourself, then run this again." }
if (git -C $root status --porcelain --untracked-files=no) { Write-Warning "The working tree has uncommitted changes - they are in the build but not in the commit." }

if (-not $SkipBuild) {
    & powershell -ExecutionPolicy Bypass -File (Join-Path $root "tools\build_exe.ps1")
    if ($LASTEXITCODE) { throw "build failed" }
}
$download = Join-Path $root "build\app\Pipsphere-Setup-$version.exe"  # what people download
if (-not (Test-Path $download)) { throw "$download not found - build first" }
# Copies of 1.4 only accept an update named PIP-Setup-<version>.exe: the manifest points at the same file under that
# name. Drop this (and point the manifest at $download) once 1.4 no longer matters (ADR-077).
$setup = Join-Path $root "build\app\PIP-Setup-$version.exe"
Copy-Item $download $setup -Force
$manifest = Join-Path $root "build\app\PIP-update.json"
Remove-Item $manifest -ErrorAction SilentlyContinue  # a fresh manifest for a fresh build (the Mac asset is merged later)

& $py (Join-Path $root "tools\sign_release.py") sign --version $version --repo $Repo --asset "windows-x64=$setup" `
    --notes-file $NotesFile --firmware $firmware --out $manifest
if ($LASTEXITCODE) { throw "signing failed" }

$assets = @($download, $setup, $manifest)
if ($DryRun) {
    Write-Host "dry run - would run: gh release create $tag $($assets -join ' ') --draft --title `"Pipsphere $version`" --notes-file $NotesFile --target $head --repo $Repo"
    exit 0
}
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw "GitHub CLI (gh) not found - winget install GitHub.cli, then gh auth login" }
$existing = $null  # "release not found" goes to stderr, which PowerShell 5.1 would turn into a fatal error
try { $existing = gh release view $tag --repo $Repo --json isDraft 2>$null | ConvertFrom-Json } catch { $existing = $null }
if ($existing) {
    if (-not $existing.isDraft) { throw "$tag is already published - bump the version in host\pyproject.toml" }
    gh release upload $tag @assets --clobber --repo $Repo
} else {
    gh release create $tag @assets --draft --title "Pipsphere $version" --notes-file $NotesFile --target $head --repo $Repo
}
if ($LASTEXITCODE) { throw "gh failed" }
Write-Host ""
Write-Host "Draft release $tag is ready: https://github.com/$Repo/releases (only you can see it)."
Write-Host "Check it, then publish it yourself:  gh release edit $tag --draft=false --repo $Repo"
Write-Host "Installed copies find it within ~6 hours (Settings > Updates > Check now: at once)."
