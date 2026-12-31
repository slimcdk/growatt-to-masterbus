# Provider and installation matrix

Use this file to choose a bridge, not to declare a permanent winner. Recheck each upstream before installation because commands, packages, and FreeCAD compatibility can change.

## Bridge families

| Project | Shape | Good fit | Verify before use |
|---|---|---|---|
| [neka-nat/freecad-mcp](https://github.com/neka-nat/freecad-mcp) | FreeCAD add-on plus external MCP process | Existing FreeCAD users who want a small bridge and can rely on FreeCAD Python for advanced work | Current package name, add-on path, port, tool list, release/commit, supported FreeCAD versions |
| [contextform/freecad-mcp](https://github.com/contextform/freecad-mcp) | Alternative FreeCAD MCP implementation with its own installer/tool surface | Users preferring its higher-level operations and installer | Repository activity, exact installation commands, overlap with other bridges, platform support |
| [spkane/freecad-addon-robust-mcp-server](https://github.com/spkane/freecad-addon-robust-mcp-server) | Developer-oriented bridge/workbench | Debugging, automation, or isolation workflows that need its architecture | Maintenance state, deployment model, host compatibility, feature overlap |
| [ghbalf/freecad-ai](https://github.com/ghbalf/freecad-ai) | AI workbench inside FreeCAD; also contains MCP client/server features | Users wanting an in-FreeCAD agent UI, structured CAD tools, skills, and validation concepts | It is a larger application, not merely a drop-in transport; platform notes and license obligations |

Prefer one bridge per FreeCAD session. A second bridge is justified only by a capability that cannot be reached through the first bridge plus FreeCAD Python, and only after checking port and document-ownership conflicts.

## Installation methods

| Method | Advantages | Costs and risks | Update story |
|---|---|---|---|
| Existing installation | No new code or config; lowest disruption | Provenance may be unclear; can be stale or broken | Record detected command/version/ref if discoverable |
| Upstream package/launcher | Easiest for friends and cross-machine onboarding | Executes the publisher's current dependency graph; behavior may change | Use the package manager's normal update/rollback flow |
| Source at release/branch | Inspectable and editable; easy to test pending fixes | Requires build tooling; branch can drift | Pull deliberately, review diff/changelog, rerun doctor |
| Source at exact commit | Reproducible snapshot; strongest audit trail | Manual refresh; security fixes are not automatic | Compare old/new commits, then update explicitly |

Pinning is a recommendation for reproducibility, not a gate. State what the user gains and loses, then let them choose.

## Selection questions

1. Is FreeCAD already installed, and how was it packaged?
2. Does the task need narrow modeling tools, arbitrary Python, screenshots, assemblies, or only script generation?
3. Must the same setup work on Linux, macOS, and Windows?
4. Does the user prefer easiest setup, exact reproducibility, or development/debugging features?
5. Which host needs the MCP registration, and does it accept stdio/local process servers?

Record the answers before installation.
