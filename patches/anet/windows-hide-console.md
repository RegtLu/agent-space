# Windows Console-Window Suppression Patch for ANet Go Binary

On Windows, when `anet.exe` is launched from a console-less parent (`pythonw.exe`,
`wscript.exe`, or `ANetDesktop.exe` with `CREATE_NO_WINDOW`), any child `exec.Command`
spawned by `anet.exe` without `CREATE_NO_WINDOW` / `HideWindow: true` creates a
visible flashing black console window on the user's desktop.

Apply this Windows helper (`cmd/anet/hide_windows.go` + `cmd/anet/hide_other.go`)
and call `hideBackgroundWindow(c)` before `c.Start()` / `c.Run()` / `c.CombinedOutput()`
in:
- `cmd/anet/maintenance_proxy.go` (`exec.Command(st.Current.Path, os.Args[1:]...)`)
- `cmd/anet/maintenance_service.go` (`exec.Command("reg.exe", args...)`)
- `cmd/anet/daemon.go` (`startDaemonDetached`: `exec.Command(exe, launch)`)
- `cmd/anet/supervise.go` (`pipeChild`: `exec.Command(r.Path, "daemon", "--supervised")`)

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
