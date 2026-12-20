# RudezSuite 2.3.0

RudezSuite is a Windows desktop app for running saved commands, launching
groups of applications and working with text and files.

[Install and start](#install-and-start) · [New in 2.3.0](#new-in-230) · [Application features](#application-features) · [Local data](#commands-and-local-data)

![RudezSuite Command Center with a saved Python calendar command selected, its details on the right and the December calendar in the console](docs/images/command-center.png)

*Command Center in the Ocean theme. The screenshots use a demo workspace.
Your first launch includes Daily Tools and an empty command list.*

## Install and start

Install Python, then run the following commands from the repository folder.

```bat
python -m pip install -r requirements.txt
python rudez_suite.py
```

You can also use `install_requirements.bat` and `run_rudez_suite.bat`.
Windows integrations such as global hotkeys and Outlook require Windows and
the matching desktop applications.

Press **Shift+X** to open the Manager. In **Command Center**, choose **Add**
to save your first command or **Import** to load an existing command file.

## New in 2.3.0

### Launch a group of applications

Open **Applications** from the workspace tabs, the **Navigate** sidebar or
the **Tools** menu. Here, choosing **Writing desk** selects Calculator,
File Explorer and Notepad. **Start Selected** opens all three together.

![Applications tab with the Writing desk group selected and three highlighted apps in a library of nine](docs/images/launch-group.png)

1. Use **Browse Applications...** to select executables or shortcuts, or search with **Choose from Start Menu...**.
2. Select one app and choose **Edit Selected** to set arguments, environment variables or a working folder.
3. Select the apps you want together and choose **Save Selected as Group**. To reuse them in workflows or schedules, choose **Add Selected to Commands**.

Each workspace stores its library and groups in `applications.json`. Workspace
copies, profile snapshots, command packs and backups include this file.
Removing a launcher leaves the installed app in place.

Apps stay open when you quit RudezSuite or switch workspaces. Process and
workflow stop controls can still close them. Standard shortcuts resolve to
their executable at launch. Store and advertised shortcuts can open
through the Windows Shell. In those cases, or when an app reuses an existing
instance, RudezSuite may have no child process to control.

### Search the console

Console input and search now have separate rows that expand with the window.
Use **Find Next** to move through matching output.

## Application features

| Application settings | Command palette |
| --- | --- |
| ![Notepad launcher configured to open notes.txt in the Public Documents folder](docs/images/application-editor.png) | ![Command palette showing six saved commands matching the word open](docs/images/command-palette.png) |
| Use **Edit Selected** to open a specific file when you launch an app. | Press **Shift+Z**, type part of a name or category, then press **Enter** to run the selected command. |

### Daily Tools

In **Command Center**, click **Tools...** at the bottom and choose
**Daily Tools**. This example uses **JSON Beautifier / Minifier** to turn
one line of JSON into indented output. Leave **Allow file/app/clipboard changes**
unchecked to preview the result without replacing your clipboard.

![Daily Tools with favorite tools on the left, single-line JSON in the input pane and the formatted result below](docs/images/daily-tools.png)

### More features

- Manage commands with editing, deletion, import and export.
- Change the global hotkeys for the palette and Manager.
- Choose a runtime, check commands before running them and manage running processes.
- Configure Daily Tools, mark favorites and review tool history.
- Open Cockpit, build workflows and manage profiles, themes, notifications and extensions.
- Minimize to the system tray or choose **Quit Application** in the Manager.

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
