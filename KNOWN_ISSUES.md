# Known issues

From a review of the whole code base on 2026-12-29 (commit 072c327). Nothing here
has been fixed yet.

Issues were reproduced with fake tools unless marked *(from reading)*. No chip or
board was touched. **T** means there is a test marked `@known_bug('ID')`.

## H: can damage a chip or a board's contents

| ID | Problem | Where |
| --- | --- | --- |
| H1 **T** | Clicking Upload twice while the code is not compiled uploads **forever**. The second click overwrites `handler_id`, so the first `child-exited` handler is never disconnected and starts a new upload after every upload. It stops only on an error or when Gremlin closes, and wears out the flash. | `gremlin.py:283`, `gremlin.py:453` |
| H2 **T** | A fuse value typed as hex is ignored unless Enter is pressed. The window shows the typed value, the old one is written. Save stores the typed value, so the file and the chip differ. | `chip_utils.py:643`, `chip_utils.py:446` |
| H3 **T** | On 11 chips the three "Internal RC" clock settings write the start-up time (SUT bits) of the next one. "Slowly rising" writes `11`, which is reserved. Affected: ATmega48, 88, 168, 164, 324, 644P, 640, 1280, 1281, 2560, 2561. ATmega328P and ATtiny45 are correct. | `bin` in `AVR_fuses.xml` |
| H4 | Closing the chip window or quitting during a write kills `avrdude` half way, without a warning. | `chip_utils.py:353`, `gremlin.py:660` |
| H5 **T** | Fuse boxes the selected chip does not have keep the previous chip's values and are still written. ATmega8, 16, 32, 8515, 8535, ATtiny13 and 26 have no `efuse`. ATtiny12 and 15 have a single `fuse` byte that is ignored completely, so the window shows another chip's fuses. | `chip_utils.py:81`, `chip_utils.py:643` |
| H6 **T** | Without a selected chip, operations run with `-p None`. | `chip_utils.py:348` |
| H7 **T** | `code_compiled` is set when the compile starts, not when it succeeds. After a failed compile, Upload skips compiling and can send the previous build. | `gremlin.py:454` |
| H8 **T** | Listing the ports opens each one, at startup and whenever the port menu opens. That resets boards with auto-reset, which restarts a running sketch. | `gremlin.py:243` |
| H9 | "Write" for the whole chip also writes fuses and lock bits, without asking. Only Erase asks. *(from reading)* | `chip_utils.py:469` |

## B: broken or unfinished

| ID | Problem | Where |
| --- | --- | --- |
| B1 | First start fails: without `arduino-cli` in `toolpath` (default `~/arduino`) an error dialog is followed by a crash. Preferences are disabled, so the path can only be set by editing `preferences.ini`. | `gremlin.py:218` |
| B2 **T** | File > Quit and Ctrl+Q do nothing, `delete_event()` is called without its `window` argument. | `gremlin.py:644` |
| B3 **T** | Write EEPROM never reports success or failure, its callback `self.write_eeprom` does not exist. | `chip_utils.py:546` |
| B4 **T** | Chip info fails on current VTE, `feed_child()` takes `bytes` and no length. | `chip_utils.py:740` |
| B5 **T** | Read flash, Erase and Info fail when they are the first action, because `work_dir` is not set. After a board change they use a deleted folder. | `chip_utils.py:485`, `:735`, `:737` |
| B6 **T** | Sketches and Examples menu items do not open. They run `gremlin.py`, which has no `#!` line, instead of `main.py`. | `gremlin.py:717` |
| B7 | The Sketches menu lists the toolchain folder instead of `filepath`. `rstrip('.gremlin')` also strips letters from names, `timer.gremlin` becomes `t`. | `gremlin.py:706` |
| B8 | Preferences return immediately. The dialog behind it reads the keys `local` and `remote`, which no longer exist. | `gremlin.py:199`, `preferences.py:33` |
| B9 **T** | Burn bootloader and Upload using programmer pass `-P -cusbtiny` for USBtinyISP. The `arduino-cli` ID is `usbtinyisp`. | `gremlin.py:331` |
| B10 **T** | Compile, Upload using programmer and Burn bootloader fail silently when no board is selected. | `gremlin.py:446` |
| B11 **T** | The serial monitor stops for good at the first byte that is not valid UTF-8: a wrong baud rate, or a character such as `°` split between two reads. Text with such characters is also cut short, because `insert()` gets `len(text)` instead of a byte count. | `serial_window.py:88`, `:91` |
| B12 | The serial port stays open during an upload. Errors from opening a port (busy, no permission, unplugged) are not handled. *(errors: from reading)* | `serial_window.py:67`, `:73` |
| B13 | View log fails when `log.txt` does not exist, which is the case unless Gremlin was started with `run.sh`. | `view_log.py:41` |
| B14 **T** | A file with an unindented one-word line containing `:` (`//TODO:`, `public:`) stops Gremlin from starting, or breaks after saving. Comments containing `:` show up as functions. | `gremlin.py:629` |
| B15 | After a file fails to open, undo no longer works in that window. | `gremlin.py:500` |
| B16 | The status bar stays at "Compiling ..." after a successful compile. Burn bootloader and Upload using programmer never show a result. | `gremlin.py:456` |
| B17 | `run.sh` breaks on file names with spaces, on relative file names, and when started as `bash run.sh`. It creates `~/.gremlin`, which nothing uses. | `run.sh` |
| B18 | Only 6 of 33 chips load without an error dialog: ATmega48, 88, 168, 328P, 644P and ATtiny45. 20 have no clock settings and 25 have no brown-out widgets. | `chip_utils.py:121`, `:196` |
| B19 | `avrdude` 7.1 has no part named ATmega164 or ATmega324 (it has ATmega164P and so on). | `AVR_fuses.xml` |
| B20 | `custom.css` has no effect, GTK 3.20 renamed the selectors (`entry`, `textview`). | `custom.css` |

Editor details: search jumps to the next match with every letter typed.
Replace cuts off text with non-ASCII characters. Replace all needs a selection.
Go to line fails on anything but a number, and `0` goes to the last line. Enter
after an unindented `return` inserts `retur`. Lines that merely start with `pass`
or `break` (`passed = true`) are unindented. The Backspace code never runs
(`Backspace` should be `BackSpace`) and calls a method that does not exist.

## P: Gremlin syntax

Each of these is valid-looking code that is converted wrongly or rejected.

| ID | Problem |
| --- | --- |
| P1 **T** | Strings containing `:`, `//` or `#` lose their semicolon: `Serial.println("Temp: ")` does not compile. A brace in a string adds or removes a closing brace. |
| P2 **T** | An empty line or an unindented comment inside a function ends the function. The next line reports an indentation error. |
| P3 **T** | Functions can only return `void`, `int`, `bool`, `float` or `long`. |
| P4 **T** | `switch`, `case` and `? :` are not supported. `struct`, `class` and `enum` blocks are not either *(from reading)*. |
| P5 **T** | Every `:` on a line is replaced, including those in comments and in `':'`. Names ending in `for`, `if` or `while` can be mistaken for keywords. |
| P6 **T** | `/* */` comments with indented lines containing `:` are rejected. |
| P7 | Statements cannot span several lines. |

Most of these have the same cause: the parser searches raw text. Separating
strings and comments from code first would solve P1, P5 and P6 together.

## Missing features

- Preferences dialog and a first-run setup
- Sending on the serial monitor (the button says "Send (to be done)"), and more
  baud rates than 9600, 38400 and 115200
- Remembering the board, port and programmer
- Board options such as the old Nano bootloader (`arduino:avr:nano:cpu=atmega328old`)
- Boards from other packages, only IDs starting with `arduino` are listed
- More programmers, for example USBasp and Arduino as ISP
- A cancel button for compile and upload
- Compiler errors that lead to the right line in the Gremlin source
- Opening and saving `.hex` files in the chip window, not only `.gcp`
- Installing libraries and boards
- A warning before Export hex overwrites a file, and when a file changed on disk
- Packaging: a `.desktop` file, installation, and removal of `src/Makefile.am`
