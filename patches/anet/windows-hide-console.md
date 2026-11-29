# Windows Console-Window Suppression Patch for ANet Go Binary

On Windows, when `anet.exe` is launched from a console-less parent (`pythonw.exe`,
`wscript.exe`, or `ANetDesktop.exe` with `CREATE_NO_WINDOW`), any child `exec.Command`
spawned by `anet.exe` without `CREATE_NO_WINDOW` / `HideWindow: true` creates a
visible flashing black console window on the user's desktop.

Apply `windows-hide-console.patch` after `execution-reliability.patch`.
It includes platform helpers, the four call sites and a Windows test which starts
real child processes and checks `GetConsoleWindow() == 0`.

The patched call sites are:
- `cmd/anet/maintenance.go` (`exec.Command(st.Current.Path, os.Args[1:]...)`)
- `cmd/anet/maintenance_service.go` (`exec.Command("reg.exe", args...)`)
- `cmd/anet/main.go` (`startDaemonDetached`: `exec.Command(exe, launch)`)
- `cmd/anet/maintenance.go` (`pipeChild`: `exec.Command(r.Path, "daemon", "--supervised")`)

Windows ignores `CREATE_NO_WINDOW` together with `DETACHED_PROCESS` or
`CREATE_NEW_CONSOLE`. Clear those two flags, preserving the process-group and
job-breakaway flags. Hiding a console after creation is insufficient.

## cmd/anet/hide_windows.go

```go
//go:build windows

package main

import (
	"os/exec"
	"syscall"
)

const createNoWindow = 0x08000000

func hideBackgroundWindow(c *exec.Cmd) {
	if c.SysProcAttr == nil {
		c.SysProcAttr = &syscall.SysProcAttr{}
	}
	c.SysProcAttr.HideWindow = true
	c.SysProcAttr.CreationFlags &^= 0x00000008 | 0x00000010
	c.SysProcAttr.CreationFlags |= createNoWindow
}
```

## cmd/anet/hide_other.go

```go
//go:build !windows

package main

import "os/exec"

func hideBackgroundWindow(c *exec.Cmd) {}
```
