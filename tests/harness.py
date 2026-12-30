"""Drive Gremlin's windows without touching a toolchain, serial port or chip.

Importing this module stubs out everything that can reach hardware, so import it
before gremlin or chip_utils:

* the working directory becomes a temporary folder with its own preferences.ini
* arduino-cli and avrdude are replaced by a script that only logs its arguments
* serial.Serial is replaced by FakeSerial, and one fake port is reported
* error dialogs are collected in `messages` instead of blocking the test
"""
import atexit
import errno
import glob
import os
import shutil
import stat
import sys
import tempfile
import traceback
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SANDBOX = tempfile.mkdtemp(prefix='gremlin-test-')
TOOLS = os.path.join(SANDBOX, 'tools')
CALLS = os.path.join(SANDBOX, 'calls.log')
EXIT_CODE = os.path.join(SANDBOX, 'exit_code')
DELAY = os.path.join(SANDBOX, 'delay')
FAKE_PORT = '/dev/ttyUSB0'
FAKE_PORTS = [FAKE_PORT, '/dev/ttyS0', '/dev/ttyS1']

os.environ['NO_AT_BRIDGE'] = '1'
os.environ['GSETTINGS_BACKEND'] = 'memory'
atexit.register(shutil.rmtree, SANDBOX, True)
tempfile.tempdir = SANDBOX

for name in ('src', 'AVR_fuses.xml', 'untitled.gremlin'):
	os.symlink(os.path.join(REPO, name), os.path.join(SANDBOX, name))
os.makedirs(os.path.join(SANDBOX, 'sketches'))
os.makedirs(os.path.join(TOOLS, 'examples'))
with open(os.path.join(SANDBOX, 'preferences.ini'), 'w') as f:
	f.write('[paths]\ntoolpath = %s\nfilepath = %s/sketches\n' % (TOOLS, SANDBOX))
for tool in ('arduino-cli', 'avrdude'):
	path = os.path.join(TOOLS, tool)
	with open(path, 'w') as f:
		f.write('#!/bin/bash\n'
				'if [ "$1 $2" = "board listall" ]; then\n'
				'	echo "Board Name     FQBN"\n'
				'	echo "Arduino Uno     arduino:avr:uno"\n'
				'	exit 0\n'
				'fi\n'
				'echo "%s $*" >> "%s"\n'
				'for argument; do case $argument in\n'
				# avrdude -U memory:r:file:format creates the file
				'	*:r:*) file=${argument#*:r:}; echo "${argument%%%%:*}" > "${file%%:?}" ;;\n'
				# avrdude -t reads commands until quit
				'	-t) while [ "$line" != quit ] && read line; do echo "typed $line" >> "%s"; done ;;\n'
				'esac; done\n'
				'delay=$(cat "%s")\n'
				'[ $delay = 0 ] || { sleep $delay; echo finished >> "%s"; }\n'
				# one exit code per call, the last one stays
				'read code < "%s"\n'
				'[ $(wc -l < "%s") = 1 ] || sed -i 1d "%s"\n'
				'exit $code\n' % (tool, CALLS, CALLS, DELAY, CALLS, *[EXIT_CODE] * 3))
	os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

os.chdir(SANDBOX)
sys.path.insert(0, os.path.join(REPO, 'src'))

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('GtkSource', '3.0')
gi.require_version('Vte', '2.91')
from gi.repository import Gtk, Gdk, GLib, GObject
import serial

opened_ports = []		# every port the app tried to open
broken_ports = []		# ports that raise an error when opened or read
messages = []			# text of every error dialog
questions = []			# text of every question
answers = []			# replies to the next questions, yes when empty
callback_errors = []	# exceptions raised inside GTK callbacks

class FakeSerial:
	def __init__(self, port = None, baudrate = 9600, *args, **kwargs):
		opened_ports.append(port)
		if port in broken_ports:
			raise serial.SerialException('could not open port %s' % port)
		self.port = self.portstr = self.name = port
		self.baudrate = baudrate
		self.is_open = True
		self.chunks = []

	def inWaiting(self):
		if self.port in broken_ports:
			raise OSError(errno.EIO, 'Input/output error')	# as from pyserial
		return len(self.chunks[0]) if self.chunks else 0

	in_waiting = property(inWaiting)

	def read(self, size = 1):
		return self.chunks.pop(0) if self.chunks else b''

	def flushInput(self):
		pass

	reset_input_buffer = flushInput

	def close(self):
		self.is_open = False

serial.Serial = FakeSerial

_real_glob = glob.glob
def _fake_glob(pattern, *args, **kwargs):
	if pattern.startswith('/dev/'):
		return [port for port in FAKE_PORTS if port.startswith(pattern.rstrip('*'))]
	return _real_glob(pattern, *args, **kwargs)
glob.glob = _fake_glob

import gremlin
import chip_utils

gremlin.GUI.show_message = lambda self, message: messages.append(str(message))
chip_utils.GUI.show_message = lambda self, message: messages.append(str(message))
real_ask = getattr(chip_utils.GUI, 'ask', None)

def _ask(self, message, button_label):
	questions.append(message)
	return answers.pop(0) if answers else True

chip_utils.GUI.ask = _ask
chip_utils.GUI.show_success = lambda self: messages.append('Success')

_real_run = chip_utils.GUI.run
def _safe_run(self, cmd, *args):
	script, option, arguments = cmd.partition(' --avrdude /usr/bin/avrdude ')
	if option and 'src/avr_batch.py' in script:
		_real_run(self, '%s --avrdude %s/avrdude %s' % (script, TOOLS, arguments), *args)
		return
	program, arguments = cmd.split(None, 1)
	if os.path.basename(program) != 'avrdude':
		raise AssertionError('refusing to run %r' % cmd)
	_real_run(self, '%s/avrdude %s' % (TOOLS, arguments), *args)
chip_utils.GUI.run = _safe_run

def _record_callback_error(type_, value, tb):
	callback_errors.append(''.join(traceback.format_exception(type_, value, tb)))
sys.excepthook = _record_callback_error


def known_bug(issue):
	"""Mark a test that fails because of `issue` in KNOWN_ISSUES.md.

	Once the bug is fixed unittest reports an "unexpected success": delete the
	decorator and the entry in KNOWN_ISSUES.md."""
	def decorate(function):
		function.known_issue = issue
		return unittest.expectedFailure(function)
	return decorate


def pump(milliseconds = 300):
	"run the GTK main loop for a while"
	loop = GLib.MainLoop()
	GLib.timeout_add(milliseconds, loop.quit)
	loop.run()


def pump_until(condition, timeout = 5000):
	"run the GTK main loop until condition() is true or the time is up"
	deadline = GLib.get_monotonic_time() + timeout * 1000
	while not condition() and GLib.get_monotonic_time() < deadline:
		pump(20)
	return bool(condition())


def calls(word = ''):
	"command lines the fake tools received"
	with open(CALLS) as f:
		return [line for line in f.read().splitlines() if word in line]


def has_handler(menuitem):
	"whether something is connected to the item, or to it being toggled"
	names = ['activate'] + (['toggled'] if isinstance(menuitem, Gtk.CheckMenuItem) else [])
	return any(GObject.signal_handler_find(menuitem, GObject.SignalMatchType.ID, 
					GObject.signal_lookup(name, menuitem), 0, None, None, None) for name in names)


def set_exit_code(*codes):
	"""Exit code of the fake arduino-cli and avrdude. With several codes each
	call uses the next one, and the last one is used from then on."""
	with open(EXIT_CODE, 'w') as f:
		f.write(''.join('%s\n' % code for code in codes))


def set_delay(seconds):
	"make the fake tools slow, they log `finished` when they were not stopped"
	with open(DELAY, 'w') as f:
		f.write(str(seconds))


def click(widget):
	"a real mouse click, which moves the focus before the button is released"
	seat = Gdk.Display.get_default().get_default_seat()
	for type_ in (Gdk.EventType.ENTER_NOTIFY, Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE):
		event = Gdk.Event.new(type_)
		event.window = widget.get_event_window()
		event.set_device(seat.get_pointer())
		event.set_source_device(seat.get_pointer())
		event.x = event.y = 5
		if type_ != Gdk.EventType.ENTER_NOTIFY:
			event.button.button = 1
		Gtk.main_do_event(event)
		pump(20)


def right_click(widget):
	"press the right button, menus open before it is released"
	event = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
	event.window = widget.get_window()
	event.set_device(Gdk.Display.get_default().get_default_seat().get_pointer())
	event.x = event.y = 5
	event.button.button = 3
	widget.event(event)
	pump(50)


def press(widget, key, modifiers = 0):
	"press a key while widget has the focus"
	widget.grab_focus()
	display = Gdk.Display.get_default()
	keyval = Gdk.keyval_from_name(key)
	event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
	event.window = widget.get_toplevel().get_window()
	event.set_device(display.get_default_seat().get_keyboard())
	event.keyval = keyval
	event.hardware_keycode = Gdk.Keymap.get_for_display(display).get_entries_for_keyval(keyval)[1][0].keycode
	event.state = modifiers
	Gtk.main_do_event(event)


def answer_dialog(label):
	"click the button with this label in the next message dialog"
	def click():
		for window in Gtk.Window.list_toplevels():
			if isinstance(window, Gtk.MessageDialog) and window.get_visible():
				for button in window.get_action_area().get_children():
					if button.get_label() == label:
						button.clicked()
						return False
		return True
	GLib.timeout_add(20, click)


@unittest.skipUnless(Gtk.init_check()[0], 'no display, use xvfb-run')
class GuiTestCase(unittest.TestCase):
	def setUp(self):
		open(CALLS, 'w').close()
		set_exit_code(0)
		set_delay(0)
		for list_ in (opened_ports, broken_ports, messages, questions, 
						answers, callback_errors):
			list_.clear()
		sys.argv = ['main.py']
		self.gui = gremlin.GUI()
		self.addCleanup(self.close)
		self.get('checkbutton1').set_active(True)	# no Save As dialog on compile

	def close(self):
		if self.gui.work_dir:
			shutil.rmtree(self.gui.work_dir, True)
		self.gui.window.destroy()

	def get(self, name):
		return self.gui.builder.get_object(name)

	def select_board(self):
		self.get('arduino_combo').set_active(0)

	def type_in(self, entry, text, key = None):
		"type in a box, and then press Enter or Tab"
		entry.grab_focus()
		entry.set_text(text)
		if key == 'Enter':
			entry.activate()
		elif key == 'Tab':
			entry.get_toplevel().child_focus(Gtk.DirectionType.TAB_FORWARD)

	def assert_box(self, entry, selected, *expected):
		"check the text in the box, whether it is red, and the result of selected()"
		def state():
			color = entry.get_style_context().get_color(Gtk.StateFlags.NORMAL)
			return entry.get_text(), color.to_string() == 'rgb(255,0,0)', selected()
		pump_until(lambda: state() == expected, 1500)	# the color fades in
		pump(50)
		self.assertEqual(state(), expected)

	def wait_for_exit(self, terminal, function, *args):
		"call function and wait until the program it starts in terminal has ended"
		exits = []
		handler = terminal.connect('child-exited', lambda *a: exits.append(a))
		function(*args)
		self.assertTrue(pump_until(lambda: exits), 'nothing ran')
		terminal.disconnect(handler)

	def chip_window(self, chip = 'ATmega328P'):
		window = chip_utils.GUI(self.gui)
		self.addCleanup(window.window.destroy)
		if chip:
			window.builder.get_object('chip_combo').set_active_id(chip)
		messages.clear()
		return window
