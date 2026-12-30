"""The insert, program, remove loop of avr_batch.py. Needs no display."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from harness import REPO, TOOLS, calls, set_exit_code
import avr_batch
from avr_batch import ABSENT, PRESENT, WRONG_PART

NOTHING = (ABSENT, 'no answer')
CHIP = (PRESENT, '')
OTHER_CHIP = (WRONG_PART, 'expected signature for ATmega328P is 1E 95 0F')
REMOVED = [NOTHING] * avr_batch.MISSES_FOR_REMOVAL


class FakeProgrammer:
	"stands in for avrdude, and stops the batch after the last probe"
	def __init__(self, probes, results = ()):
		self.probes = list(probes)
		self.results = list(results)
		self.written = []

	def probe(self):
		if len(self.probes) == 1:
			self.batch.stop = True
		return self.probes.pop(0)

	def program(self, operations):
		self.written.append(operations)
		return (self.results.pop(0) if self.results else True), 'output'


class Loop(unittest.TestCase):
	def run_batch(self, probes, results = (), **options):
		self.events = []
		self.programmer = FakeProgrammer(probes, results)
		batch = avr_batch.Batch(self.programmer, ['flash:w:a.hex:a'],
				lambda event, **data: self.events.append((event, data)), **options)
		self.programmer.batch = batch
		with mock.patch.multiple(avr_batch, SETTLE = 0, POLL_PAUSE = 0):
			self.exit_code = batch.run()
		self.assertEqual(self.programmer.written,
							[['flash:w:a.hex:a']] * len(self.get('start')))
		return batch

	def get(self, name):
		return [data for event, data in self.events if event == name]

	def test_every_inserted_chip_is_written_once(self):
		batch = self.run_batch(([NOTHING, CHIP, CHIP, CHIP] + REMOVED) * 3 + [NOTHING])
		self.assertEqual((batch.passed, batch.failed), (3, 0))
		self.assertEqual([data['chip'] for data in self.get('waiting')], [1, 2, 3, 4])
		self.assertEqual(self.exit_code, avr_batch.STOPPED)

	def test_short_loss_of_contact_is_not_a_new_chip(self):
		misses = [NOTHING] * (avr_batch.MISSES_FOR_REMOVAL - 1)
		self.run_batch([CHIP] + misses + [CHIP] + misses + [CHIP, CHIP])
		self.assertEqual(len(self.programmer.written), 1)

	def test_failed_chips_are_not_in_the_total(self):
		batch = self.run_batch(([CHIP] + REMOVED) * 4 + [NOTHING], [True, False, False, True])
		self.assertEqual((batch.passed, batch.failed), (2, 2))
		# the number of a failed chip is used again
		self.assertEqual([data['chip'] for data in self.get('waiting')], [1, 2, 2, 2, 3])
		self.assertEqual([data['passed'] for data in self.get('result')], [1, 1, 1, 2])
		self.assertEqual([data['error'] for data in self.get('result')],
							[None, 'output', 'output', None])

	def test_other_chip_types_are_not_written(self):
		self.run_batch([OTHER_CHIP, OTHER_CHIP, NOTHING, OTHER_CHIP, NOTHING])
		self.assertEqual(self.programmer.written, [])
		# reported when it changes, not at every probe
		self.assertEqual([data['state'] for data in self.get('status')],
							[WRONG_PART, ABSENT, WRONG_PART, ABSENT])

	def test_empty_socket_does_not_look_like_an_error(self):
		for state, detail, expected in (
				(ABSENT, 'RST fail', 'Socket is empty'),
				(ABSENT, 'RST fail, SCK fail', 'Socket is empty'),
				(ABSENT, 'SCK fail', 'No chip (SCK fail)'),
				(ABSENT, 'no answer', 'No chip (no answer)'),
				(*OTHER_CHIP, 'Wrong chip: ' + OTHER_CHIP[1])):
			with self.subTest(detail = detail), mock.patch('builtins.print') as print_:
				avr_batch.report_text('status', state = state, detail = detail)
				self.assertEqual(print_.call_args[0][1].strip(), expected)

	def test_nothing_is_written_after_stop(self):
		self.run_batch([CHIP]) # stopped while this chip was detected
		self.assertEqual(self.programmer.written, [])

	def test_count(self):
		self.run_batch(([CHIP] + REMOVED) * 3, count = 2)
		self.assertEqual(len(self.programmer.written), 2)
		self.assertEqual(self.exit_code, avr_batch.OK)


class CommandLine(unittest.TestCase):
	def run_script(self, *arguments):
		open(os.path.join(os.getcwd(), 'calls.log'), 'w').close()
		with open('delay', 'w') as f:
			f.write('0')
		set_exit_code(0)
		return subprocess.run([sys.executable, os.path.join(REPO, 'src/avr_batch.py'),
						'--avrdude', TOOLS + '/avrdude', '--count', '1', *arguments],
						stdout = subprocess.PIPE, stderr = subprocess.STDOUT, text = True)

	def test_write_operations_are_passed_unchanged(self):
		operations = '-U flash:w:/a.hex:a -U eeprom:w:/b.hex:a -U fuse:w:0x52:m -U lock:w:0xff:m'
		result = self.run_script('-p', 'ATtiny12', '-cusbtiny', *operations.split())
		self.assertEqual(result.returncode, 0, result.stdout)
		self.assertEqual(calls(), ['avrdude -c usbtiny -P usb -p ATtiny12 -B 8 ' + end
									for end in ('-qq', '-q ' + operations)])

	def test_hex_file_and_fuses(self):
		with open('firmware.hex', 'w') as f:
			f.write(':00000001FF\n')
		path = os.path.abspath('firmware.hex')
		for option, mode in ((), 'w'), (('--verify-only', ), 'v'):
			result = self.run_script('firmware.hex', '--lfuse', '0xe2', *option)
			self.assertEqual(result.returncode, 0, result.stdout)
			self.assertTrue(calls()[-1].endswith('-q -U flash:%s:%s:i -U lfuse:%s:0xe2:m' %
													(mode, path, mode)), calls())

	def test_wrong_options_run_nothing(self):
		write = ('-U', 'flash:w:/a.hex:a')
		for arguments in ((), ('-U', 'flash:r:/a.hex:a'), ('missing.hex', ),
							(*write, 'firmware.hex'), (*write, '--verify-only'),
							(*write, '--lfuse', '0xe2')):
			with self.subTest(arguments = arguments):
				self.assertEqual(self.run_script(*arguments).returncode, avr_batch.USAGE)
				self.assertEqual(calls(), [])


if __name__ == '__main__':
	unittest.main()
