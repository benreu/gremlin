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
| B28 | Enter after an unindented `return` inserts `retur`. | `gremlin.py:711` |
| B29 | Enter after a line that merely starts with `pass` or `break` (`passed = true`) unindents the next line. | `gremlin.py:711` |
| B30 | Go to line fails on anything but a number, and `0` goes to the last line. | `gremlin.py:211` |
| B31 | Search skips a match that starts at the cursor. It jumps to the next match with every letter typed, and Replace leaves matches that directly follow another one for last. | `gremlin.py:177` |
| B32 | The code for Backspace never runs (`Backspace` should be `BackSpace`), and it calls a method that does not exist. | `gremlin.py:693` |
| B33 | Search and Replace ignore upper and lower case, so replacing `temp` also changes `TEMP`. | `gremlin.py:82` |

## Missing features

- Sending on the serial monitor (the button says "Send (to be done)"), and more
  baud rates than 9600, 38400 and 115200
- Remembering the board, port and programmer
- Board options such as the old Nano bootloader (`arduino:avr:nano:cpu=atmega328old`)
- Boards from other packages, only IDs starting with `arduino` are listed
- More programmers, for example USBasp and Arduino as ISP
- Clock settings for 20 of the 33 chips. Their clock box is greyed out, and the
  CKSEL and SUT fuses have to be set by hand
- A cancel button for compile and upload
- Opening and saving `.hex` files in the chip window, not only `.gcp`
- Installing libraries and boards
- A warning before Export hex overwrites a file, and when a file changed on disk
- Packaging: a `.desktop` file, installation, and removal of `src/Makefile.am`
