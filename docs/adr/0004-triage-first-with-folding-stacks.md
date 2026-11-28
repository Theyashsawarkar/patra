# 4. Triage first, with stacks that fold

**Status:** Accepted  
**Date:** 2026-11-28

## Context

The panel listed every container grouped by compose project. Trouble said *that* something was wrong ("Unhealthy · up 12 minutes"), never *why*; a stack had no summary; stopped containers took full rows; at 40 containers the problems scrolled away behind healthy ones. Three directions were mocked up (a triage strip with folding stacks, a problems inbox, a dense table); the user chose the first, especially as it looks with 40 containers.

## Decision

- A strip of four tiles over the list: how many need you (and in which stacks), how many run, how many are stopped, the total CPU and memory.
- The containers that need you come first, worst first (dead, crash-looping, unhealthy), each with a one-line reason. The reasons come from Docker's inspect, which is asked only for the containers that need it (and the selected one), and cached until the container's state changes; the list itself stays one `/containers/json` per reading.
- Stacks with trouble open; healthy and stopped stacks fold into pills, two to a line. Which stacks open is worked out from the list's real height: in order, each one that still fits with the rest folded under it, so the problems never scroll away. `za` / `zR` / `zM` override that until the panel closes.
- patra draws its own row widgets (a container, a stack's header, a stopped line, a line of two pills) in the rows Vyom's list builds, so Vyom's lazy list, selection and keys stay as they are; a line of two pills is one row, and patra keeps which of the two is selected.
- The charts' history stays in patra while Vyom runs and is sampled only while the panel shows (ADR 3's spirit: an idle panel costs nothing). A chart says where the panel was closed instead of pretending the line is continuous.

## Consequences

- At 40 containers in 9 stacks everything fits on one screen; with a few containers it reads like a plain list.
- Folding is one more idea, but it is vim's own `z`.
- A reopened panel shows what was sampled before, not what happened while it was closed; following Docker all the time would cost a request per running container every few seconds for a panel that is rarely open.
- Reasons for a problem appear with the first reading (inspect is part of it); a stale inspect answer is never shown for a container whose state changed.
