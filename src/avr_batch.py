#!/usr/bin/env python3
"""Program an AVR each time one is put in the socket (AVRISP mkII + avrdude).

avrdude has no "wait for chip" option, so this polls the chip's signature
(a read, about 0.5 s), programs the chip once it answers, then waits until it
is taken out before looking for the next one.

COMMANDS
  avr_batch.py --check                       is a chip there? writes nothing
  avr_batch.py firmware.hex                  program chips until Ctrl+C
  avr_batch.py firmware.hex --count 1        program one chip, then stop
  avr_batch.py firmware.hex --verify-only    compare only, writes nothing
  avr_batch.py firmware.hex --json           one JSON object per line
  avr_batch.py -U flash:w:a.hex:i -U eeprom:w:b.hex:i -U lfuse:w:0xe2:m
                                             write these instead of a hex file

Gremlin's chip window uses the last form for its batch mode, with --log.

EXIT CODES
  0    everything passed (--check: the right chip is there)
  1    at least one chip failed (--check: no chip, or a different type)
  2    bad option, hex file or part name
  3    programmer not found, or avrdude is missing
  4    --timeout ran out while waiting for a chip
  130  stopped with Ctrl+C, SIGTERM or by closing the terminal; a write in
       progress is finished first

JSON EVENTS (field "event"), printed with --json, added to FILE with --log FILE
  waiting   chip: number of the chip it is waiting for, failed ones do not count
  status    state: absent | wrong_part, detail: avrdude's reason (on change)
  start     chip, mode: write | verify
  result    chip, ok, seconds, passed, failed, error (null when ok)
  done      passed, failed, reason: count | stopped | timeout
  error     detail, exit_code

NOTES FOR ANOTHER SESSION OR SCRIPT
  - Programming ERASES the chip first, any bootloader included.
  - Only flash is written unless --lfuse/--hfuse/--efuse/--lock are given. The
    order is flash, fuses, lock. A wrong clock or RSTDISBL/SPIEN fuse can leave
    a chip that ISP can no longer reach.
  - -U is passed to avrdude as it is, in the given order. Put lock last. The
    files are read again for every chip, do not change them during a batch.
  - Chips are swapped by hand, so the person must see the prompts live. Run it
    in a terminal they can watch, not in a command whose output only shows up
    at the end. When unattended, give --count and --timeout.
  - One process at a time can use the programmer.
  - The mkII does not power the socket; the socket needs its own supply.
  - The default -B 8 (125 kHz) suits new chips, which run at 1 MHz. Chips with
    a faster clock can take a smaller number, which is quicker.
  - A chip that stops answering (for example, set to a crystal the socket does
    not have) looks the same as a chip that was taken out.

AS A LIBRARY
  from avr_batch import Programmer, PRESENT
  p = Programmer(part="m328p")
  state, detail = p.probe()
  if state == PRESENT:
      ok, output = p.program(["flash:w:firmware.hex:i"])
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

PRESENT, ABSENT, WRONG_PART = "present", "absent", "wrong_part"
OK, FAILED, USAGE, NO_PROGRAMMER, TIMED_OUT, STOPPED = 0, 1, 2, 3, 4, 130

POLL_PAUSE = 0.3       # between probes, seconds
SETTLE = 0.5           # from first contact to programming
MISSES_FOR_REMOVAL = 3  # probes in a row without a chip

# Texts as printed by avrdude 7.1; the usbdev_open one is from older versions.
RE_NO_PROGRAMMER = re.compile(r"unable to open|usbdev_open", re.I)
RE_BAD_OPTION = re.compile(
	r"AVR part \S+ not found|cannot find programmer|invalid bit clock", re.I)
RE_WRONG_PART = re.compile(r"expected signature for .*", re.I)
RE_CONNECTION = re.compile(r"connection status: (.*)", re.I)
# What the AVRISP mkII reports without a chip in the socket. Other combinations,
# such as only "SCK fail", can be a bad contact and are shown as they are.
EMPTY_SOCKET = ("RST fail", "RST fail, SCK fail")


class AvrError(Exception):
	"""A problem that swapping chips cannot fix."""

	def __init__(self, message, exit_code):
		super().__init__(message)
		self.exit_code = exit_code


class Programmer:
	def __init__(self, part="m328p", programmer="avrispmkII", port="usb",
				 bitclock="8", avrdude="avrdude"):
		self.base = [avrdude, "-c", programmer, "-P", port, "-p", part,
					 "-B", str(bitclock)]

	def _run(self, args, timeout):
		"""Return (exit code, output). Exit code None means it hung."""
		try:
			# Own session: Ctrl+C must not cut avrdude off in mid-write.
			done = subprocess.run(
				self.base + args, stdin=subprocess.DEVNULL,
				stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
				text=True, errors="replace", timeout=timeout,
				start_new_session=True)
		except subprocess.TimeoutExpired:
			return None, "avrdude did not finish within %d s" % timeout
		except OSError as e:
			raise AvrError("cannot run %s: %s" % (self.base[0], e.strerror),
						   NO_PROGRAMMER)
		out = done.stdout.strip()
		if done.returncode:
			if RE_BAD_OPTION.search(out):
				raise AvrError(out.splitlines()[0], USAGE)
			if RE_NO_PROGRAMMER.search(out):
				raise AvrError(out, NO_PROGRAMMER)
		return done.returncode, out

	def probe(self):
		"""Read the signature. Return (PRESENT | ABSENT | WRONG_PART, detail)."""
		code, out = self._run(["-qq"], timeout=30)
		if code == 0:
			return PRESENT, ""
		wrong = RE_WRONG_PART.search(out)
		if wrong:
			return WRONG_PART, wrong.group(0).strip()
		link = RE_CONNECTION.search(out)
		if link:
			return ABSENT, link.group(1).strip()
		return ABSENT, out.splitlines()[0] if out else "no answer"

	def program(self, operations):
		"""Write (or compare) a chip. Return (ok, avrdude's output).

		operations: values for avrdude's -U option, such as "lfuse:w:0xff:m".
		"""
		args = ["-q"]
		for operation in operations:
			args += ["-U", operation]
		code, out = self._run(args, timeout=600)
		return code == 0, out


class Batch:
	"""The insert / program / remove loop."""

	def __init__(self, programmer, operations, report, mode="write",
				 count=None, timeout=None):
		self.prog, self.operations, self.report = programmer, operations, report
		self.mode, self.count, self.timeout = mode, count, timeout
		self.passed = self.failed = 0
		self.stop = False      # set by the signal handler

	def _wait_for_chip(self):
		"""True once a chip answers, False when stopped or out of time."""
		self.report("waiting", chip=self.passed + 1)
		started, last = time.monotonic(), None
		while not self.stop:
			state, detail = self.prog.probe()
			if state == PRESENT:
				time.sleep(SETTLE)
				return not self.stop
			if (state, detail) != last:
				self.report("status", state=state, detail=detail)
				last = state, detail
			if self.timeout and time.monotonic() - started >= self.timeout:
				return False
			time.sleep(POLL_PAUSE)
		return False

	def _wait_for_removal(self):
		misses = 0
		while misses < MISSES_FOR_REMOVAL and not self.stop:
			misses = 0 if self.prog.probe()[0] == PRESENT else misses + 1
			time.sleep(POLL_PAUSE)

	def run(self):
		while not self.stop and self._wait_for_chip():
			chip = self.passed + 1
			self.report("start", chip=chip, mode=self.mode)
			began = time.monotonic()
			ok, out = self.prog.program(self.operations)
			self.passed += ok
			self.failed += not ok
			self.report("result", chip=chip, ok=ok,
						seconds=round(time.monotonic() - began, 1),
						passed=self.passed, failed=self.failed,
						error=None if ok else out)
			if self.count and self.passed + self.failed >= self.count:
				return self._finish("count")
			self._wait_for_removal()
		return self._finish("stopped" if self.stop else "timeout")

	def _finish(self, reason):
		self.report("done", passed=self.passed, failed=self.failed,
					reason=reason)
		if reason == "stopped":
			return STOPPED
		if self.failed:
			return FAILED
		return TIMED_OUT if reason == "timeout" else OK


def report_json(event, file=None, **data):
	print(json.dumps({"event": event, "time": time.strftime("%H:%M:%S"),
					  **data}), file=file, flush=True)


def report_text(event, **d):
	if event == "waiting":
		text = "Insert chip %d..." % d["chip"]
	elif event == "status" and d["detail"] in EMPTY_SOCKET:
		text = "  Socket is empty"
	elif event == "status":
		text = ("  Wrong chip: %s" if d["state"] == WRONG_PART
				else "  No chip (%s)") % d["detail"]
	elif event == "start":
		text = "Chip %d: %s, do not remove" % (
			d["chip"], "verifying" if d["mode"] == "verify" else "programming")
	elif event == "result" and d["ok"]:
		text = "PASS in %.1f s (%d passed, %d failed), remove chip\a" % (
			d["seconds"], d["passed"], d["failed"])
	elif event == "result":
		text = "%s\nFAIL (%d passed, %d failed), remove chip\a" % (
			d["error"], d["passed"], d["failed"])
	elif event == "done":
		text = "Finished (%s): %d passed, %d failed" % (
			d["reason"], d["passed"], d["failed"])
	else:
		text = "ERROR: %s" % d["detail"]
	print(time.strftime("%H:%M:%S"), text, flush=True)


def byte_value(text):
	if not 0 <= int(text, 0) <= 255:
		raise ValueError
	return "0x%02x" % int(text, 0)


def write_operation(text):
	if not re.fullmatch(r"\w+:w:.+", text):
		raise ValueError
	return text


def positive(text):
	if int(text) < 1:
		raise ValueError
	return int(text)


def hex_file_operations(hex_file, verify_only, fuses):
	"""Values for avrdude's -U option. fuses: (memory, value) pairs."""
	try:
		with open(hex_file, "rb") as f:
			if f.read(1) != b":":
				raise AvrError("%s is not an Intel HEX file" % hex_file, USAGE)
	except OSError as e:
		raise AvrError("%s: %s" % (hex_file, e.strerror), USAGE)
	mode = "v" if verify_only else "w"
	return ["flash:%s:%s:i" % (mode, os.path.abspath(hex_file))] + [
		"%s:%s:%s:m" % (memory, mode, value) for memory, value in fuses]


def main():
	ap = argparse.ArgumentParser(
		description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument("hex_file", nargs="?", help="Intel HEX file for flash")
	ap.add_argument("--check", action="store_true",
					help="look for a chip once and exit")
	ap.add_argument("--verify-only", action="store_true",
					help="compare instead of writing")
	ap.add_argument("--count", type=positive, metavar="N",
					help="stop after N chips, passed or failed")
	ap.add_argument("--timeout", type=positive, metavar="SEC",
					help="stop if no chip is inserted for this long")
	ap.add_argument("--json", action="store_true", help="print JSON lines")
	ap.add_argument("--log", metavar="FILE", help="add the JSON lines to FILE")
	ap.add_argument("-U", dest="operations", action="append",
					type=write_operation, metavar="MEMORY:w:FILE:FORMAT",
					help="write this instead of a hex file, can be repeated")
	for memory in ("lfuse", "hfuse", "efuse", "lock"):
		ap.add_argument("--" + memory, type=byte_value, metavar="BYTE")
	ap.add_argument("-p", "--part", default="m328p")
	ap.add_argument("-c", "--programmer", default="avrispmkII")
	ap.add_argument("-P", "--port", default="usb")
	ap.add_argument("-B", "--bitclock", default="8",
					help="ISP clock period in microseconds (default 8)")
	ap.add_argument("--avrdude", default="avrdude", help="path to avrdude")
	a = ap.parse_args()

	fuses = [(m, getattr(a, m)) for m in ("lfuse", "hfuse", "efuse", "lock")
			 if getattr(a, m)]
	if a.operations and (a.hex_file or a.verify_only or fuses):
		ap.error("-U cannot be used with a hex file, --verify-only or fuses")

	show = report_json if a.json else report_text
	try:
		log = open(a.log, "a") if a.log else None
	except OSError as e:
		ap.error("%s: %s" % (a.log, e.strerror))

	def report(event, **data):
		if log:
			report_json(event, file=log, **data)
		show(event, **data)

	prog = Programmer(a.part, a.programmer, a.port, a.bitclock, a.avrdude)
	try:
		if a.check:
			state, detail = prog.probe()
			if state == PRESENT and not a.json:
				print("Chip present (%s)" % a.part)
			else:
				report("status", state=state, detail=detail)
			return OK if state == PRESENT else FAILED

		if a.operations:
			operations = a.operations
		elif a.hex_file:
			operations = hex_file_operations(a.hex_file, a.verify_only, fuses)
		else:
			ap.error("give a hex file, -U or --check")
		batch = Batch(prog, operations, report,
					  "verify" if a.verify_only else "write", a.count, a.timeout)

		def on_signal(signum, frame):
			batch.stop = True
			if signum == signal.SIGHUP:
				# The terminal is gone and printing to it raises an error, but
				# avrdude has to finish the chip.
				nowhere = os.open(os.devnull, os.O_WRONLY)
				os.dup2(nowhere, 1)
				os.dup2(nowhere, 2)

		for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
			signal.signal(signum, on_signal)
		return batch.run()
	except AvrError as e:
		report("error", detail=str(e), exit_code=e.exit_code)
		return e.exit_code


if __name__ == "__main__":
	sys.exit(main())
