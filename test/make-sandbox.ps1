# Generates Windows Sandbox configs for testing the StreamCut installer on a clean Windows.
# Usage (PowerShell, from anywhere):  & ".\test\make-sandbox.ps1"   then double-click test\sandbox.wsb
#   sandbox.wsb        — with the host GPU (vGPU): normal case
#   sandbox-nogpu.wsb  — without GPU: software rendering + CPU (libx264) encoding, like a PC without a graphics card
# Inside the sandbox: release\ (read-only) and out\ (writable: logs, error reports, test clips) are on the Desktop.
# .wsb needs absolute host paths, so the files are generated (and git-ignored) instead of committed.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$release = Join-Path $repo 'release'
$out = Join-Path $PSScriptRoot 'sandbox-out'
New-Item -ItemType Directory -Force $out | Out-Null
$desk = 'C:\Users\WDAGUtilityAccount\Desktop'
foreach ($cfg in @(@{ file = 'sandbox.wsb'; gpu = 'Enable' }, @{ file = 'sandbox-nogpu.wsb'; gpu = 'Disable' })) {
  $xml = @"
<Configuration>
  <VGpu>$($cfg.gpu)</VGpu>
  <Networking>Enable</Networking>
  <MemoryInMB>8192</MemoryInMB>
  <ClipboardRedirection>Enable</ClipboardRedirection>
  <MappedFolders>
    <MappedFolder>
      <HostFolder>$release</HostFolder>
      <SandboxFolder>$desk\release</SandboxFolder>
      <ReadOnly>true</ReadOnly>
    </MappedFolder>
    <MappedFolder>
      <HostFolder>$out</HostFolder>
      <SandboxFolder>$desk\out</SandboxFolder>
      <ReadOnly>false</ReadOnly>
    </MappedFolder>
  </MappedFolders>
  <LogonCommand>
    <Command>explorer.exe $desk\release</Command>
  </LogonCommand>
</Configuration>
"@
  $path = Join-Path $PSScriptRoot $cfg.file
  [System.IO.File]::WriteAllText($path, $xml, (New-Object System.Text.UTF8Encoding $false))
  "written $path"
}
