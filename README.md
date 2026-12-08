# RudezSuite 2.3.0

A Windows desktop application for managing and running your own commands.
The repository includes the application and its built-in Daily Tools, with an
empty command list on first launch.

## New in 2.3.0

- Open `Applications` from the workspace tabs, Navigate sidebar, or Tools menu.
- `Browse Applications...` selects one or several executable/shortcut files; `Choose from Start Menu...` provides a searchable application picker. No typed executable paths are required.
- Select apps and use `Edit Selected` to configure arguments, environment variables, or a working folder with Browse controls. `Start Selected` starts the selected apps together.
- `Save Selected as Group` retains a named startup group. Choosing the group selects its applications for launch. `Add Selected to Commands` creates reusable application commands in Command Center, available to workflows and schedules.
- Application libraries/groups are saved per workspace in `applications.json` and included in workspace copies, profile snapshots, command packs and backups. Removing a launcher does not uninstall the application.
- Launched applications stay open when RudezSuite quits or switches workspace. Explicit process/workflow stop controls can still terminate them.
- Standard shortcuts resolve to their executable at launch. Store/advertised shortcuts may launch through Windows Shell; no controllable child PID is guaranteed for those hand-offs or apps reusing an existing instance.
- Console input and console search each have their own expanding row. They stretch with the window instead of remaining short toolbar fields; search also has a `Find Next` button.

## Install and start

Install Python and run these commands from the repository folder:

```bat
python -m pip install -r requirements.txt
python rudez_suite.py
```

You can also use `install_requirements.bat` and `run_rudez_suite.bat`.
Windows integrations such as global hotkeys and Outlook require Windows and
the matching desktop applications.

## Application features

- Command palette, command manager, add/edit/delete, and import/export
- Configurable global hotkeys: Shift+Z for the palette and Shift+X for the manager
- Console output, process management, runtime selection, and command preflight
- Built-in Daily Tools and their configuration, favorites, and history
- Cockpit, workflows, profiles, themes, notifications, and extension management
- Tray operation and a Quit Application control in the Manager

## Commands and local data

No standalone scripts, preconfigured commands, sample commands, or script
catalogs are bundled. Add commands through the Manager or import your own
command file. The application creates its local `data/` folder automatically.

BullsEye tools and their database/file initialization resources are excluded.
The shared script runner and execution modules remain part of the application
so user-added commands continue to work.

Commands, settings, histories, logs, backups, credentials, and other runtime
data stay local and are ignored by Git. Built-in Daily Tools configuration is
kept as the repository default.

## Building a Windows installer

The `packaging/` sources and `assets/` icons are included. Run
`python packaging/build_windows.py` on Windows with the .NET Framework C#
compiler and the builder's core Python dependencies installed. The generated
installer contains its own Python runtime and does not change system Python.
Build outputs and runtime state are excluded from Git.

`release-manifest.json` records SHA-256 checksums for this repository snapshot.
The source package's standalone tools, saved commands, runtime data, and older
script collections are intentionally excluded from this snapshot.
