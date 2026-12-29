"""Checks on the .ui files and AVR_fuses.xml. Needs no display."""
import os
import re
import unittest
import xml.etree.ElementTree as xml

from harness import REPO

MODULES = ('gremlin', 'chip_utils', 'serial_window', 'preferences', 'view_log', 'parser')


def read(module, extension):
	with open(os.path.join(REPO, 'src', module + extension)) as f:
		return f.read()


class UiFiles(unittest.TestCase):
	def test_every_signal_has_a_handler(self):
		for module in MODULES:
			handlers = set(re.findall(r'def (\w+)', read(module, '.py')))
			for signal in xml.fromstring(read(module, '.ui')).iter('signal'):
				with self.subTest(module = module, handler = signal.get('handler')):
					self.assertIn(signal.get('handler'), handlers)

	def test_every_widget_the_code_asks_for_exists(self):
		for module in MODULES:
			ids = {o.get('id') for o in xml.fromstring(read(module, '.ui')).iter('object')}
			used = re.findall(r"get_object\s*\(\s*['\"](\w+)['\"]\s*\)", read(module, '.py'))
			with self.subTest(module = module):
				self.assertEqual(set(used) - ids, set())


class FuseData(unittest.TestCase):
	def setUp(self):
		root = xml.parse(os.path.join(REPO, 'AVR_fuses.xml')).getroot()
		self.chips = root.find('AVR_Fuses').findall('AVR')

	def test_each_fuse_byte_defines_every_bit_once(self):
		for chip in self.chips:
			bits = {}
			for fuse in chip.findall('Fuse'):
				bits.setdefault(fuse.get('fuseByte'), []).append(int(fuse.get('bit')))
			for name, found in bits.items():
				with self.subTest(chip = chip.get('caption'), byte = name):
					self.assertEqual(sorted(found), list(range(8)))

	def test_clock_menu_writes_the_fuses_it_describes(self):
		# `bin` (CKSEL3..0 SUT1 SUT0) is written when a clock is picked,
		# Fuse1..6 (CKSEL0..3 SUT0 SUT1) is used to recognise it again
		wrong = []
		for chip in self.chips:
			for setting in chip.findall('ClockSelection/Setting'):
				b = setting.get('bin')
				fuses = ''.join(setting.get('Fuse%d' % i) for i in range(1, 7))
				if b[3::-1] + b[:3:-1] != fuses:
					wrong.append((chip.get('caption'), setting.get('caption')))
		self.assertEqual(wrong, [])

	def test_internal_oscillator_start_up_times(self):
		# datasheet table "Start-up times for the internal calibrated RC
		# Oscillator clock selection": ATmega48A/88A/168A/328P table 9-12,
		# ATmega644 table 7-9, ATmega640/1280/1281/2560/2561 table 15.
		# SUT1..0 = 11 is reserved
		start_up = {'BOD enabled': '00', 'fast rising': '01', 'slowly rising': '10'}
		for chip in self.chips:
			for setting in chip.findall('ClockSelection/Setting'):
				source, _, power = setting.get('caption').partition(', ')
				if source == 'Internal RC' and chip.get('caption').startswith('ATmega'):
					with self.subTest(chip = chip.get('caption'), power = power):
						self.assertEqual(setting.get('bin'), '0010' + start_up[power])


if __name__ == '__main__':
	unittest.main()
