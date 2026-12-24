param(
    [Parameter(Mandatory = $true)][uint32]$TargetPid,
    [Parameter(Mandatory = $true)][string]$ToolbarTitle,
    [int]$X = 200,
    [int]$Y = 200,
    [int]$Width = 140,
    [int]$Height = 40
)
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class R {
    public delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
}
"@
# Usage: powershell -File cade_resize.ps1 <TargetPid> <ToolbarTitle> [X] [Y] [Width] [Height]
# Finds the toolbar window by exact title and repositions/resizes it to an
# on-screen location (useful after a corrupted DialogPosition.CATSettings).
$script:hwnd = [IntPtr]::Zero
$cb = {
    param($h, $l)
    $p = 0
    [void][R]::GetWindowThreadProcessId($h, [ref]$p)
    if ($p -eq $TargetPid) {
        $t = New-Object System.Text.StringBuilder 256
        [void][R]::GetWindowText($h, $t, 256)
        if ($t.ToString() -eq $ToolbarTitle) { $script:hwnd = $h }
    }
    return $true
}
[void][R]::EnumWindows($cb, [IntPtr]::Zero)
if ($script:hwnd -eq [IntPtr]::Zero) { Write-Output "NOT FOUND"; exit 1 }
$r = New-Object R+RECT
[void][R]::GetWindowRect($script:hwnd, [ref]$r)
Write-Output ("BEFORE rect=(" + $r.L + "," + $r.T + ")-(" + $r.R + "," + $r.B + ")")
[void][R]::SetWindowPos($script:hwnd, [IntPtr]::Zero, $X, $Y, $Width, $Height, 0x0004)
Start-Sleep -Milliseconds 500
[R+RECT]$r2 = New-Object R+RECT
[void][R]::GetWindowRect($script:hwnd, [ref]$r2)
Write-Output ("AFTER  rect=(" + $r2.L + "," + $r2.T + ")-(" + $r2.R + "," + $r2.B + ")")
