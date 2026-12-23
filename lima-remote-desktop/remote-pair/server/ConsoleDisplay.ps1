# Inspect by default. Apply once on the physical console user's active plan.
param([switch]$Apply, [ValidateRange(1,3600)][int]$LockedSeconds=10)
$ErrorActionPreference = 'Stop'

function Invoke-PowerConfig {
    $result = & powercfg.exe @args
    if ($LASTEXITCODE) { throw 'Power configuration command failed' }
    return $result
}

function Get-TimeoutValues([string]$Setting) {
    $values = @(Invoke-PowerConfig /qh SCHEME_CURRENT SUB_VIDEO $Setting |
        ForEach-Object { if ($_ -match '(0x[0-9a-f]+)\s*$') { [Convert]::ToInt32($Matches[1],16) } })
    if ($values.Count -lt 2) { throw "Cannot read $Setting" }
    return $values[-2..-1]
}

$beforeIdle = Get-TimeoutValues VIDEOIDLE
$beforeLock = Get-TimeoutValues VIDEOCONLOCK
if ($Apply) {
    foreach ($i in 0,1) {
        $mode = @('/setacvalueindex','/setdcvalueindex')[$i]
        # A zero normal display timer prevented lock timeout on the tested PC.
        if ($beforeIdle[$i] -eq 0) {
            Invoke-PowerConfig $mode SCHEME_CURRENT SUB_VIDEO VIDEOIDLE 604800
        }
        Invoke-PowerConfig $mode SCHEME_CURRENT SUB_VIDEO VIDEOCONLOCK $LockedSeconds
    }
    Invoke-PowerConfig /setactive SCHEME_CURRENT
}

if (-not ('ConsolePanel' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Threading;
public static class ConsolePanel {
    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate uint Notify(IntPtr ctx, uint type, IntPtr settings);
    [StructLayout(LayoutKind.Sequential)]
    private struct Target { public Notify handler; public IntPtr context; }
    [DllImport("powrprof.dll")] static extern uint PowerSettingRegisterNotification(ref Guid id, uint flags, ref Target target, out IntPtr handle);
    [DllImport("powrprof.dll")] static extern uint PowerSettingUnregisterNotification(IntPtr handle);
    private static AutoResetEvent changed = new AutoResetEvent(false);
    static volatile int value = -1;
    static uint Update(IntPtr ctx, uint type, IntPtr data) {
        if (data != IntPtr.Zero && Marshal.ReadInt32(data,16)==4) {
            value=Marshal.ReadInt32(data,20);
            changed.Set();
        }
        return 0;
    }
    public static int Read() {
        Guid id=new Guid("6fe69556-704a-47a0-8f24-c28d936fda47");
        Target target=new Target {handler=Update,context=IntPtr.Zero};
        IntPtr token;
        uint err=PowerSettingRegisterNotification(ref id, 2, ref target, out token);
        if(err!=0) throw new Exception("Power notification error "+err);
        try { changed.WaitOne(3500); return value; }
        finally {PowerSettingUnregisterNotification(token);GC.KeepAlive(target.handler);}
    }
}
'@
}
[PSCustomObject]@{
    PreviousIdleACDC = $beforeIdle
    PreviousLockACDC = $beforeLock
    IdleACDC = Get-TimeoutValues VIDEOIDLE
    LockACDC = Get-TimeoutValues VIDEOCONLOCK
    ConsoleDisplay = [ConsolePanel]::Read() # 0 off, 1 on, 2 dim, -1 no response
}
