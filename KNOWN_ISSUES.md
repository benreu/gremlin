# Known issues

From a review of the whole code base on 2026-12-29. The problems that could damage
a chip, the broken menu items and the Gremlin syntax converter are fixed, see the
git history.

The chip window was tried with an AVRISP mkII on three chips:

- ATmega328P: info, reading and verifying everything, writing the flash, writing
  the whole chip including the fuses it already had, and a batch of four chips.
- ATmega644P: info, reading and verifying everything, writing the whole chip, a
  batch of one chip, changing fuses (CKDIV8, EESAVE and the brown-out level),
  Erase, and locking and unlocking.
- ATtiny45: the same as the ATmega644P, writing the flash and the EEPROM
  separately, and in a batch a write that fails and closing the window.

Other chips and programmers and changing the clock source were tested with fake
tools only.

Issues were reproduced with fake tools unless marked *(from reading)*. **T** means
there is a test marked `@known_bug('ID')`.

## B: broken or unfinished

| ID | Problem | Where |
| --- | --- | --- |
| B17 | `run.sh` breaks on file names with spaces, on relative file names, and when started as `bash run.sh`. It creates `~/.gremlin`, which nothing uses. | `run.sh` |
| B18 | Only 6 of 33 chips load without an error dialog: ATmega48, 88, 168, 328P, 644P and ATtiny45. 20 have no clock settings and 25 have no brown-out widgets. | `chip_utils.py:136`, `:211` |
| B19 | `avrdude` 7.1 has no part named ATmega164 or ATmega324 (it has ATmega164P and so on). | `AVR_fuses.xml` |
| B20 | `custom.css` has no effect, GTK 3.20 renamed the selectors (`entry`, `textview`). | `custom.css` |
| B22 | Examples open in place. Compiling saves the file, so changes to an example overwrite the original. | `gremlin.py:818` |
| B24 | When the Arduino is unplugged while the serial monitor is open, the monitor stops without a message and stays open. | `serial_window.py:112` |
| B25 | A file with zero bytes in it (UTF-16 text, for example) opens without an error, but only up to the first one. Saving or compiling then overwrites the file with that part. | `gremlin.py:637` |

Editor details: search jumps to the next match with every letter typed.
Replace cuts off text with non-ASCII characters. Replace all needs a selection.
Go to line fails on anything but a number, and `0` goes to the last line. Enter
after an unindented `return` inserts `retur`. Lines that merely start with `pass`
or `break` (`passed = true`) are unindented. The Backspace code never runs
(`Backspace` should be `BackSpace`) and calls a method that does not exist.

## Missing features

- Sending on the serial monitor (the button says "Send (to be done)"), and more
  baud rates than 9600, 38400 and 115200
- Remembering the board, port and programmer
- Board options such as the old Nano bootloader (`arduino:avr:nano:cpu=atmega328old`)
- Boards from other packages, only IDs starting with `arduino` are listed
- More programmers, for example USBasp and Arduino as ISP
- A cancel button for compile and upload
- Opening and saving `.hex` files in the chip window, not only `.gcp`
- Installing libraries and boards
- A warning before Export hex overwrites a file, and when a file changed on disk
- Packaging: a `.desktop` file, installation, and removal of `src/Makefile.am`
