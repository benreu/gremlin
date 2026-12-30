# Gremlin

A small GTK 3 IDE for Arduino/AVR written in Python. It edits sketches (plain
Arduino C++ or the indentation-based Gremlin syntax), compiles and uploads them
with `arduino-cli`, and reads and writes chips with `avrdude`.

## Safety: this program drives real hardware

- **Do not launch the app to test a change.** It works on the real toolchain,
  ports and programmer. Use the tests, they replace all of these with fakes.
- Never open a serial port except for the serial monitor: opening it resets the
  attached Arduino.
- Do not run `avrdude`, `arduino-cli upload` or `arduino-cli burn-bootloader`
  unless the user asks for that exact action. A wrong fuse can lock a chip.
- The user may have Gremlin open and be programming a chip. Do not kill running
  instances, and do not delete `/tmp/gremlin-*` folders you did not create.
- Fuse changes (`AVR_fuses.xml`, anything that builds `-U ?fuse:w:`) need a test
  and a datasheet reference.

## Commands

Run from the repository root.

```sh
xvfb-run -a python3 -m unittest discover -s tests     # everything, about 60 s

# the same tests in parallel, about 25 s
(cd tests
xvfb-run -a python3 -m unittest test_parser test_static test_batch &
xvfb-run -a python3 -m unittest test_gui.MainWindow &
xvfb-run -a python3 -m unittest test_gui.Menus &
xvfb-run -a python3 -m unittest test_gui.Closing &
xvfb-run -a python3 -m unittest test_gui.ChipWindow &
xvfb-run -a python3 -m unittest test_gui.ChipFuses &
xvfb-run -a python3 -m unittest test_gui.BatchMode &
xvfb-run -a python3 -m unittest test_gui.Terminals &
wait)

./src/main.py [file]                                  # the real app, see Safety
```

There is no build step, linter or CI. Packages are listed in `README`.

## Layout

| File | Purpose |
| --- | --- |
| `src/main.py` | Entry point |
| `src/gremlin.py` | Main window: editor, search, boards, ports, compile, upload |
| `src/parser.py` | Gremlin syntax to Arduino C++ |
| `src/chip_utils.py` | Chip window: flash, EEPROM, fuses, lock bits, `.gcp` files |
| `src/avr_batch.py` | Script that writes every chip put in the socket, for batch mode |
| `src/terminal.py` | Terminal that shows the output of the programs, with copying |
| `src/typed_combo.py` | Finds a row of a combo box by typing, for boards and chips |
| `src/serial_window.py` | Serial monitor (receive only) |
| `src/view_log.py` | Shows `log.txt`, which only `run.sh` writes |
| `src/preferences.py` | Reads and writes `preferences.ini`, and the dialog for it |
| `src/*.ui` | Glade files, one per window |
| `AVR_fuses.xml` | Fuse bits, clock and brown-out settings per chip |
| `arduino.lang` | Syntax highlighting, has to be installed by hand |
| `untitled.gremlin` | Template shown for a new file |
| `preferences.ini` | Per-user `toolpath` and `filepath`, not in git |
| `src/Makefile.am` | Left over from the removed autotools build |

## How it works

- **One process per main window.** New, Open and Recent start another
  `./src/main.py`. The chip window runs inside the main window's process, so
  quitting the main window ends it too.
- **Work folder.** `check_work_dir()` creates `/tmp/gremlin-<random>/sketch/`.
  Selecting another board deletes and recreates it, which is why the board
  cannot be changed while a program runs. Chip window code must start every
  operation with `prepare()`, which picks up the current folder.
- **Compile.** The buffer is converted (or copied, in Arduino mode) to
  `sketch/sketch.ino`, then `arduino-cli compile` runs in a VTE terminal.
- **Batch mode.** The toggle in the chip window makes Write start
  `avr_batch.py` in the terminal. The script finds chips by reading the signature
  over and over, and passes the `-U` options of a single write to avrdude. Stop
  sends Ctrl+C. The script catches that and SIGHUP (window closed), and finishes
  the chip first. The files are in a `gremlin-batch-` folder of its own and not in
  the work folder, which other chip windows overwrite and Quit deletes.
- **Gremlin syntax.** Blocks start with `:` and are indented with tabs, see
  `README`. `parser.convert()` first hides comments and the contents of strings
  (`hide_text()`), joins statements that span several lines, then adds braces,
  semicolons and parentheses. It is not a C++ parser: code it does not know is
  passed on, and mistakes in it are left to the compiler. Mistakes in the
  indentation raise `ParseError` with a line number.
- **Line numbers must not change.** Closing braces go on an empty line or behind
  the previous code, so that compiler errors show the line in the editor. The
  only exception is a brace between two preprocessor lines, which needs a line.

## Conventions

- Indent Python with **tabs** (`src/main.py` is the exception). Match the
  existing style: `def name (self, arg):`, single quotes, `%` formatting.
- Signal handlers are named in the `.ui` files and connected with
  `connect_signals(self)`. Rename both sides together.
- Paths are relative to the repository root, so the working directory matters.
- GTK 3, GtkSourceView 3 and VTE 2.91 only.

## Traps

- **Fuse logic is inverted.** A ticked box means programmed, which is bit 0.
- **Two encodings per clock setting** in `AVR_fuses.xml`: `bin` is CKSEL3..0,
  SUT1, SUT0 and is what gets written. `Fuse1`..`Fuse6` is CKSEL0..3, SUT0, SUT1
  and is used to recognise the setting. They have to agree.
- **Do not set `ARDUINO_DIRECTORIES_DATA`** to the toolpath for `arduino-cli`. It
  would stop looking in `~/.arduino15` and the board list would be empty.
- **Only one program may run in a terminal at a time.** In the main window check
  `is_busy()`, in the chip window `prepare()`. Start programs with `run()`, never
  with `spawn_async()` directly. Overlapping programs once made Gremlin upload in an endless loop.
- **Typing in the board and chip boxes emits `changed`** for every letter, and
  `ATmega8` is on the way to `ATmega88`. Only `TypedCombo.changed()` tells whether
  something was selected. `board_is_selected()` and `check_typed_chip()` stop
  operations while the box shows anything else.
- **VTE and GTK take byte lengths**, not `len(str)`. Pass `-1` for text and
  `bytes` to `feed_child()`.
- **Exceptions in callbacks are only printed.** In a `GLib.timeout_add` callback
  they also stop the timer without any visible sign.
- `src/parser.py` shares its name with a standard library module that Python
  3.10 removed. Use Python 3.10 or newer.

## Fixing bugs

`KNOWN_ISSUES.md` lists confirmed bugs with an ID. Many have a test marked
`@known_bug('ID')`, which is expected to fail. After a fix the run reports an
"unexpected success": remove the decorator and the entry in `KNOWN_ISSUES.md`.
Add a test for anything that changes a command line sent to `avrdude` or
`arduino-cli`.
