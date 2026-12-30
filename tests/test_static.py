"""Checks on the .ui files, AVR_fuses.xml and run.sh. Needs no display."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as xml

from harness import REPO
import gremlin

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


class FindSketches(unittest.TestCase):
	def test_only_sketches_and_folders_that_contain_some(self):
		with tempfile.TemporaryDirectory() as folder:
			for name in ('b.gremlin', 'A.ino', 'notes.txt', 'empty/x.txt', '.git/c.ino', 'Pump/v2/timer.gremlin'):
				path = os.path.join(folder, name)
				os.makedirs(os.path.dirname(path), exist_ok = True)
				open(path, 'w').close()
			os.symlink(folder, os.path.join(folder, 'loop'))
			self.assertEqual(gremlin.find_sketches(folder), [
				('A.ino', folder + '/A.ino'),
				('b', folder + '/b.gremlin'),
				('Pump', [('v2', [('timer', folder + '/Pump/v2/timer.gremlin')])])])
			self.assertEqual(gremlin.find_sketches(folder + '/missing'), [])


class RunScript(unittest.TestCase):
	def setUp(self):
		"a copy of run.sh that starts a fake main.py"
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.folder = os.path.realpath(folder.name)
		self.app = os.path.join(self.folder, 'my gremlin')
		self.home = os.path.join(self.folder, 'home')
		os.makedirs(self.app + '/src')
		os.mkdir(self.home)
		shutil.copy(os.path.join(REPO, 'run.sh'), self.app)
		with open(self.app + '/src/main.py', 'w') as f:
			f.write('import os, sys\nprint(os.getcwd(), sys.argv[1:])\nsys.exit("an error")\n')

	def run_script(self, cwd, *command):
		with open(self.app + '/log.txt', 'w') as f:
			f.write('the previous log\n')
		result = subprocess.run(command, cwd = cwd, env = dict(os.environ, HOME = self.home),
								stdout = subprocess.PIPE, stderr = subprocess.STDOUT, text = True)
		self.assertEqual(result.stdout, '')
		with open(self.app + '/log.txt') as f:
			return f.read()

	def test_run_script(self):
		os.symlink(self.app + '/run.sh', self.folder + '/gremlin')
		cases = (
				(self.app, ['./run.sh'], []),
				(self.app, ['bash', 'run.sh'], []),
				(self.app, ['sh', 'run.sh'], []),
				(self.app, ['./run.sh', ''], []),
				(self.home, [self.app + '/run.sh'], []),
				(self.home, ['../my gremlin/run.sh', 'x.ino'], [self.home + '/x.ino']),
				(self.home, ['../gremlin', 'My  sketch/*.ino'], [self.home + '/My  sketch/*.ino']),
				(self.home, [self.app + '/run.sh', '/a b/x.ino'], ['/a b/x.ino']))
		for cwd, command, expected in cases:
			with self.subTest(cwd = cwd, command = command):
				self.assertEqual(self.run_script(cwd, *command), '%s %s\nan error\n' % (self.app, expected))
		self.assertEqual(os.listdir(self.home), [])


class FuseData(unittest.TestCase):
	def setUp(self):
		root = xml.parse(os.path.join(REPO, 'AVR_fuses.xml')).getroot()
		self.chips = root.find('AVR_Fuses').findall('AVR')

	def test_avrdude_knows_every_chip(self):
		"the name of the chip is passed to avrdude as it is"
		try:
			with open('/etc/avrdude.conf', errors = 'replace') as f:
				names = re.findall(r'^\s*desc\s*=\s*"(.+?)"', f.read(), re.M)
		except FileNotFoundError:
			self.skipTest('no /etc/avrdude.conf')
		self.assertEqual({chip.get('caption') for chip in self.chips} - set(names), set())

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
