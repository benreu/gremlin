"""The real windows on top of fake tools. Needs a display: use xvfb-run."""
import itertools
import os
import shutil
import unittest
from unittest import mock

import harness
from gi.repository import Gdk, GLib, Gtk
from harness import GuiTestCase, calls, pump_until
import gremlin


class MainWindow(GuiTestCase):
	def test_boards_come_from_arduino_cli(self):
		self.assertEqual([tuple(row) for row in self.get('arduino_store')],
							[('Arduino Uno', 'arduino:avr:uno')])

	def test_compile_uses_the_selected_board(self):
		self.select_board()
		self.wait_for_exit(self.gui.terminal, self.gui.compile_clicked, None)
		self.assertEqual(calls(), ['arduino-cli compile -b arduino:avr:uno -e ./sketch/sketch.ino'])

	def test_upload_compiles_first(self):
		self.select_board()
		self.gui.com_port = harness.FAKE_PORT
		self.gui.upload_clicked(None)
		pump_until(lambda: len(calls()) >= 2)
		self.assertEqual([call.split()[1] for call in calls()], ['compile', 'upload'])

	def status(self):
		return self.get('statusbar1').get_message_area().get_children()[0].get_text()

	def test_two_upload_clicks_upload_once(self):
		self.select_board()
		self.gui.com_port = harness.FAKE_PORT
		self.gui.upload_clicked(None)
		self.gui.upload_clicked(None)
		pump_until(lambda: len(calls()) > 2, 1500)
		self.assertEqual([call.split()[1] for call in calls()], ['compile', 'upload'])
		self.assertEqual(self.status(), 'Successful')

	def test_upload_after_a_failed_compile_compiles_again(self):
		self.select_board()
		self.gui.com_port = harness.FAKE_PORT
		harness.set_exit_code(1)
		self.wait_for_exit(self.gui.terminal, self.gui.compile_clicked, None)
		self.assertEqual(self.status(), 'Compile failed!')
		self.wait_for_exit(self.gui.terminal, self.gui.upload_clicked, None)
		self.assertEqual([call.split()[1] for call in calls()], ['compile', 'compile'])

	def test_upload_after_a_compile_does_not_compile_again(self):
		self.select_board()
		self.gui.com_port = harness.FAKE_PORT
		self.wait_for_exit(self.gui.terminal, self.gui.compile_clicked, None)
		self.assertEqual(self.status(), 'Compiled')
		self.wait_for_exit(self.gui.terminal, self.gui.upload_clicked, None)
		self.assertEqual([call.split()[1] for call in calls()], ['compile', 'upload'])

	def test_editing_during_a_compile_makes_it_outdated(self):
		self.select_board()
		def compile_and_edit():
			self.gui.compile_clicked(None)
			self.gui.source_buffer.insert_at_cursor('x')
		self.wait_for_exit(self.gui.terminal, compile_and_edit)
		self.assertFalse(self.gui.code_compiled)

	def test_board_cannot_change_while_a_program_runs(self):
		self.select_board()
		self.gui.compile_clicked(None)
		self.assertFalse(self.get('arduino_combo').get_sensitive())
		pump_until(lambda: not self.gui.running_windows)
		self.assertTrue(self.get('arduino_combo').get_sensitive())

	def test_code_has_the_focus_at_the_start(self):
		self.assertIs(self.gui.window.get_focus(), self.gui.source_view)

	def test_program_that_cannot_start_is_reported(self):
		self.select_board()
		self.gui.exe = '/nonexistent/arduino-cli'
		self.gui.compile_clicked(None)
		pump_until(lambda: harness.messages)
		self.assertEqual(len(harness.messages), 1)
		self.assertFalse(self.gui.code_compiled)
		self.assertFalse(self.gui.is_busy())

	def test_burn_bootloader_shows_its_result(self):
		self.select_board()
		self.wait_for_exit(self.gui.terminal, self.gui.burn_bootloader_activated, None)
		self.assertEqual(calls(), ['arduino-cli burn-bootloader -b arduino:avr:uno -P avrispmkii'])
		self.assertEqual(self.status(), 'Successful')

	def port_names(self):
		self.gui.populate_ports()
		return [item.get_label() for item in self.get('menu4').get_children()[1:]]

	def test_listing_ports_does_not_open_them(self):
		self.assertIn(harness.FAKE_PORT, self.port_names())
		self.assertEqual(harness.opened_ports, [])

	def test_placeholder_ports_are_not_listed(self):
		exists = lambda port: port != '/dev/ttyS1'
		with mock.patch.object(self.gui, 'serial_port_exists', exists):
			self.assertEqual(self.port_names(), ['/dev/ttyS0', harness.FAKE_PORT])

	def test_port_that_cannot_be_opened_is_reported(self):
		harness.broken_ports.append(harness.FAKE_PORT)
		self.gui.com_port = harness.FAKE_PORT
		self.gui.serial_monitor_button_clicked(None)
		self.assertEqual(harness.messages, ['could not open port ' + harness.FAKE_PORT])
		self.assertIsNone(self.gui.serial_instance)

	def test_quit_menu_item(self):
		self.gui.source_buffer.set_modified(False)
		with mock.patch.object(gremlin.Gtk, 'main_quit') as main_quit:
			self.gui.quit_activated(None)
		main_quit.assert_called_once()

	def test_nothing_runs_without_a_board(self):
		self.gui.com_port = harness.FAKE_PORT
		for action in (self.gui.compile_clicked, self.gui.upload_clicked, 
						self.gui.burn_bootloader_activated, 
						self.gui.upload_using_programmer_activated):
			with self.subTest(action = action.__name__):
				self.gui.statusbar.push(1, '')
				action(None)
				self.assertEqual(self.status(), 'No board selected!')
				self.get('arduino_combo').popdown()
		pump_until(calls, 300)
		self.assertEqual(calls(), [])

	def add_boards(self):
		"select the Arduino Uno in a list with more boards"
		for name in ('Uno WiFi', 'Mega ADK', 'Yún'):
			self.get('arduino_store').append(['Arduino ' + name, 'arduino:avr:' + name.lower()])
		self.select_board()

	def type_board(self, text, key = None):
		self.type_in(self.get('arduino_entry'), text, key)

	def assert_board_box(self, *expected):
		"check the text in the box, whether it is red, and the selected board"
		self.assert_box(self.get('arduino_entry'), lambda: self.gui.board_tag, *expected)

	def test_typing_does_not_select_a_board(self):
		self.add_boards()
		self.gui.code_compiled = True
		folder = self.gui.work_dir
		for text in ('Arduino Mega ADK', 'mega', ''):
			self.type_board(text)
			self.assert_board_box(text, False, 'arduino:avr:uno')
		self.type_board('arduino uno', 'Enter')
		self.assert_board_box('Arduino Uno', False, 'arduino:avr:uno')
		# selecting another board deletes these
		self.assertEqual((self.gui.work_dir, self.gui.code_compiled), (folder, True))
		self.assertTrue(os.path.isdir(folder))

	def test_enter_or_leaving_the_box_selects_the_typed_board(self):
		self.add_boards()
		for key in ('Enter', 'Tab'):
			for text, expected in (('mega', ('Arduino Mega ADK', False, 'arduino:avr:mega adk')),
									('yun', ('Arduino Yún', False, 'arduino:avr:yún')),
									('uno', ('uno', True, 'arduino:avr:yún')),
									('', ('Arduino Yún', False, 'arduino:avr:yún')),
									('ARDUINO UNO', ('Arduino Uno', False, 'arduino:avr:uno'))):
				with self.subTest(key = key, text = text):
					folder = self.gui.work_dir
					self.type_board(text, key)
					self.assert_board_box(*expected)
					self.assertEqual(self.gui.work_dir != folder, text not in ('uno', ''))
		self.assertEqual(harness.messages + harness.callback_errors, [])

	def test_board_suggestions(self):
		self.add_boards()
		completion = self.get('arduino_completion')
		store = self.get('arduino_store')
		for box in (completion, self.get('arduino_combo')):
			self.assertEqual(len(box.get_cells()), 1)
		# GTK splits the accents from the letters before it calls this
		for text, expected in (('uno', ['Uno', 'Uno WiFi']), ('yu\u0301n', ['Yún']), ('yun', ['Yún'])):
			self.assertEqual([row[0] for row in store if self.gui.board_box.is_match(completion, text, row.iter)],
							['Arduino ' + name for name in expected])
		self.type_board('uno')
		self.assertTrue(completion.emit('match-selected', store, store[1].iter))
		self.assert_board_box('Arduino Uno WiFi', False, 'arduino:avr:uno wifi')

	def test_nothing_runs_while_the_box_shows_another_board(self):
		self.add_boards()
		self.gui.com_port = harness.FAKE_PORT
		for action in (self.gui.compile_clicked, self.gui.upload_clicked,
						self.gui.burn_bootloader_activated,
						self.gui.upload_using_programmer_activated,
						lambda menuitem: harness.click(self.get('button2'))):
			with self.subTest(action = action.__name__):
				self.gui.statusbar.push(1, '')
				self.type_board('mega')
				action(None)
				self.assertEqual(self.status(), "Press Enter to select the board 'mega'")
				self.assertTrue(self.get('arduino_entry').is_focus())
				self.assert_board_box('mega', False, 'arduino:avr:uno')
		pump_until(calls, 300)
		self.assertEqual(calls(), [])

	def test_typed_board_is_not_selected_while_a_chip_is_written(self):
		# the box loses the focus when it is disabled, and selecting a board
		# would delete the file that is being written
		self.add_boards()
		window = self.chip_window()
		window.builder.get_object('flash_buffer').set_text(':00000001FF')
		self.type_board('mega')
		folder = self.gui.work_dir
		harness.set_delay(0.5)
		window.write_flash_clicked(None)
		self.assertTrue(pump_until(calls))
		harness.pump(100)
		self.assertFalse(self.get('arduino_entry').is_focus())
		self.assertTrue(os.path.exists(folder + '/flash.hex'))
		self.assert_board_box('mega', False, 'arduino:avr:uno')
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))
		self.assertEqual(self.gui.work_dir, folder)
		self.type_board('mega', 'Enter')
		self.assert_board_box('Arduino Mega ADK', False, 'arduino:avr:mega adk')

	def test_only_functions_are_listed(self):
		self.gui.filename = os.path.join(harness.SANDBOX, 'todo.gremlin')
		with open(self.gui.filename, 'w') as f:
			f.write('//TODO:\n// see: x\nhttp://x.org\npublic:\n\nvoid setup ():\n\tx()\n')
		self.gui.load_code_from_file()
		self.assertEqual([tuple(row) for row in self.get('function_store')], [('setup', 5)])

	def open_unreadable_file(self, content = b'// 5 \xb5s\n', message = "can't decode"):
		"a window for a sketch that is not UTF-8, which cannot be opened"
		path = os.path.join(harness.SANDBOX, 'unreadable.ino')
		harness.messages.clear()
		with open(path, 'wb') as f:
			f.write(content)
		with mock.patch.object(gremlin.sys, 'argv', ['main.py', path]):
			gui = gremlin.GUI()
		self.addCleanup(gui.window.destroy)
		self.addCleanup(lambda: shutil.rmtree(gui.work_dir))
		self.assertEqual(len(harness.messages), 1)
		self.assertIn(message, harness.messages[0])
		self.assertEqual(gui.source_buffer.get_property('text'), '')
		return gui, path

	def test_undo_works_after_a_file_failed_to_open(self):
		buffer_ = self.open_unreadable_file()[0].source_buffer
		self.assertFalse(buffer_.can_undo())
		buffer_.insert_at_cursor('int a;')
		self.assertTrue(buffer_.can_undo())
		buffer_.undo()
		self.assertEqual(buffer_.get_property('text'), '')

	def test_opening_a_file_cannot_be_undone(self):
		self.assertNotEqual(self.gui.source_buffer.get_property('text'), '')
		self.assertFalse(self.gui.source_buffer.can_undo())

	def test_file_that_failed_to_open_is_not_overwritten(self):
		cases = ((b'// 5 \xb5s\n', "can't decode"),
				(b'v\0o\0i\0d\0', 'unreadable.ino is not UTF-8 text'))	# UTF-16
		for content, message in cases:
			with self.subTest(content = content):
				gui, path = self.open_unreadable_file(content, message)
				gui.source_buffer.insert_at_cursor('int a;')
				gui.builder.get_object('arduino_combo').set_active(0)
				for action in (gui.file_save, lambda: gui.compile_clicked(None)):
					with mock.patch.object(gui, 'file_save_as') as file_save_as:
						action()
					file_save_as.assert_called_once_with()		# asks for a name
					with open(path, 'rb') as f:
						self.assertEqual(f.read(), content)
				self.assertTrue(pump_until(lambda: not gui.running_windows))

	def test_example_is_saved_as_a_new_file(self):
		folder = os.path.join(harness.TOOLS, 'examples', 'Basics')
		example = os.path.join(folder, 'Blink.ino')
		copy = os.path.join(harness.SANDBOX, 'sketches', 'Blink.ino')
		os.mkdir(folder)
		self.addCleanup(shutil.rmtree, folder)
		with open(example, 'w') as f:
			f.write('original')
		with mock.patch.object(gremlin.sys, 'argv', ['main.py', example]):
			gui = gremlin.GUI()
		self.addCleanup(gui.window.destroy)
		self.addCleanup(lambda: shutil.rmtree(gui.work_dir))
		gui.builder.get_object('arduino_combo').set_active(0)
		dialog = gui.builder.get_object('filechooserdialog2')

		def read(path):
			with open(path) as f:
				return f.read()

		def answer(response):
			"answer the Save As dialog, and count how often it opens"
			shown.append(dialog.get_current_name())
			GLib.timeout_add(300, dialog.response, response)
		shown = []
		handler = dialog.connect('map', lambda dialog: answer(Gtk.ResponseType.CANCEL))
		self.assertEqual(gui.window.get_title(), 'Blink.ino Gremlin')
		gui.source_buffer.set_text('changed')
		self.assertEqual(gui.window.get_title(), '*Blink.ino Gremlin')
		gui.file_save()
		gui.compile_clicked(None)
		self.assertEqual(shown, ['Blink.ino', 'Blink.ino'])
		self.assertTrue(gui.source_buffer.get_modified())
		self.assertFalse(os.path.exists(copy))
		self.assertTrue(pump_until(lambda: not gui.running_windows))

		dialog.disconnect(handler)
		dialog.connect('map', lambda dialog: answer(Gtk.ResponseType.ACCEPT))
		gui.file_save()
		self.addCleanup(os.remove, copy)
		self.assertEqual(read(copy), 'changed')
		gui.source_buffer.set_text('changed again')
		gui.file_save()		# this is an ordinary file now
		self.assertEqual(len(shown), 3)
		self.assertEqual(read(copy), 'changed again')
		self.assertEqual(read(example), 'original')
		self.assertEqual(harness.messages, [])

	def test_replace_with_special_characters(self):
		code = self.gui.source_buffer
		self.get('imagemenuitem12').activate()
		self.get('searchentry1').set_text('temp')
		self.gui.search_settings.set_search_text('temp')	# the entry waits a moment
		for replacement in ('°', '20 °C, 30 µs', ''):
			for button, expected in (('button15', 'a %s b temp'), ('button16', 'a %s b %s')):
				with self.subTest(replacement = replacement, button = button):
					code.set_text('a temp b temp')
					code.place_cursor(code.get_start_iter())
					self.gui.search_forward()
					self.get('searchentry2').set_text(replacement)
					self.get(button).clicked()
					self.assertEqual(code.get_property('text'), expected.replace('%s', replacement))
		self.assertEqual(harness.callback_errors, [])

	def test_search_selects_the_matches_in_order(self):
		code = self.gui.source_buffer
		entry = self.get('searchentry1')
		selected = lambda: tuple(i.get_offset() for i in code.get_selection_bounds())
		self.get('button16').get_parent().show()
		self.gui.find_forward_button_clicked(None)		# nothing to search for
		code.set_text('tea temp ten temp')
		code.place_cursor(code.get_start_iter())

		def type_letter(text):
			entry.set_text(text)
			entry.emit('search-changed')		# it waits a moment, and then does it again
			return selected()
		self.assertEqual([type_letter(text) for text in ('t', 'te', 'tem', 'temp', 'tempo', 'temp')],
			[(0, 1), (0, 2), (4, 7), (4, 8), (4, 8), (4, 8)])
		for action, expected in ((entry.activate, (13, 17)),
								(lambda: self.gui.find_forward_button_clicked(None), (4, 8)),
								(lambda: self.gui.find_backward_button_clicked(None), (13, 17)),
								(lambda: self.gui.find_backward_button_clicked(None), (4, 8)),
								# without a selection it starts at the cursor
								(lambda: (code.place_cursor(code.get_iter_at_offset(13)), entry.activate()), (13, 17)),
								# Find with a selected text stays there
								(lambda: (type_letter('x'), self.gui.find_menuitem_activated(None), entry.emit('search-changed')), (13, 17))):
			action()
			self.assertEqual(selected(), expected)
		self.assertEqual(entry.get_text(), 'temp')
		self.assertEqual(harness.callback_errors, [])

	def test_match_case(self):
		code = self.gui.source_buffer
		match_case = self.get('match_case')
		selected = lambda: tuple(i.get_offset() for i in code.get_selection_bounds())
		self.gui.search_settings.set_search_text('temp')
		self.get('searchentry2').set_text('x')
		code.set_text('TEMP temp Temp temp')
		code.place_cursor(code.get_start_iter())
		self.assertTrue(match_case.get_active())
		self.assertEqual((match_case.get_label(), match_case.get_tooltip_text()), (None, 'Match case'))
		self.gui.search_forward()
		self.assertEqual(selected(), (5, 9))
		self.gui.search_forward()
		self.assertEqual(selected(), (15, 19))
		self.get('button16').clicked()
		self.assertEqual((code.get_property('text'), self.status()), ('TEMP x Temp x', 'Replaced: 2'))
		code.place_cursor(code.get_start_iter())
		match_case.clicked()
		self.assertEqual(selected(), (0, 4))
		self.get('button16').clicked()
		self.assertEqual((code.get_property('text'), self.status()), ('x x x x', 'Replaced: 2'))
		match_case.clicked()
		self.assertTrue(self.gui.search_settings.get_case_sensitive())

	def test_replace_goes_through_the_matches_in_order(self):
		code = self.gui.source_buffer
		self.gui.search_settings.set_search_text('a')
		self.get('searchentry2').set_text('xa')
		code.set_text('aaba')
		code.select_range(code.get_iter_at_offset(0), code.get_iter_at_offset(1))
		texts = []
		for i in range(3):
			self.get('button15').clicked()
			texts.append(code.get_property('text'))
		self.assertEqual(texts, ['xaaba', 'xaxaba', 'xaxabxa'])

	def test_replace_all_needs_no_selection(self):
		code = self.gui.source_buffer
		self.get('searchentry2').set_text('t')
		for search, expected, count in (('temp', 't + t', 2), ('none', 'temp + temp', 0), ('', 'temp + temp', 0)):
			with self.subTest(search = search):
				code.set_text('temp + temp')
				self.gui.search_settings.set_search_text(search)
				self.assertFalse(code.get_has_selection())
				self.get('button16').clicked()
				self.assertEqual(code.get_property('text'), expected)
				self.assertEqual(self.status(), 'Replaced: %s' % count)
				if count > 0:
					code.undo()		# all of them at once
					self.assertEqual(code.get_property('text'), 'temp + temp')

	def test_enter_indents_the_next_line(self):
		code = self.gui.source_buffer
		cases = (
				('\tif x:', '\t\t'),
				('\tx = 1', '\t'),
				# the end of a block
				('\t\treturn x', '\t'),
				('\tbreak;', ''),
				('\tcontinue', ''),
				# there is no block
				('return', ''),
				('    return x;', '    '),
				# these only start with the same letters
				('passed = true', ''),
				('\tpassed = true', '\t'),
				('\tbreak_time = 5', '\t'),
				('\treturns(x)', '\t'))
		for line, indent in cases:
			with self.subTest(line = line):
				code.set_text(line)
				code.place_cursor(code.get_end_iter())
				harness.press(self.gui.source_view, 'Return')
				self.assertEqual(code.get_property('text'), line + '\n' + indent)
		self.assertEqual(harness.callback_errors, [])

	def test_backspace_removes_one_level(self):
		code = self.gui.source_buffer
		for text, expected in (('\t\t', '\t'), ('\t', ''), ('\tx', '\t')):
			with self.subTest(text = text):
				code.set_text(text)
				code.place_cursor(code.get_end_iter())
				harness.press(self.gui.source_view, 'BackSpace')
				self.assertEqual(code.get_property('text'), expected)
		self.assertEqual(harness.callback_errors, [])

	def test_go_to_line(self):
		code = self.gui.source_buffer
		entry = self.get('entry2')
		code.set_text('one\ntwo\nthree\nfour')
		self.gui.statusbar.push(1, 'Compiled')
		cursor_line = lambda: code.get_iter_at_mark(code.get_insert()).get_line() + 1
		for text, expected in (('2', 2), (' 3 ', 3), ('0', 1), ('4', 4), ('-5', 1), ('99', 4), ('9' * 20, 4), ('1', 1)):
			with self.subTest(text = text):
				self.type_in(entry, text, 'Enter')
				self.assertEqual(cursor_line(), expected)
		self.type_in(entry, '3', 'Enter')
		for text in ('abc', '2.5', '0x2'):
			with self.subTest(text = text):
				self.type_in(entry, text, 'Enter')
				self.assertEqual((cursor_line(), self.status()), (3, 'Not a line number'))
				self.type_in(entry, '', 'Enter')
				self.assertEqual((cursor_line(), self.status()), (3, 'Compiled'))
		self.assertEqual(harness.callback_errors, [])

	def serial_monitor(self):
		self.gui.com_port = harness.FAKE_PORT
		self.gui.serial_monitor_button_clicked(None)
		monitor = self.gui.serial_instance
		self.addCleanup(monitor.destroy)
		return monitor

	def assert_received(self, monitor, chunks, expected):
		"check the text in the serial monitor after these reads"
		monitor.ser.chunks = list(chunks)
		self.assertTrue(pump_until(lambda: not monitor.ser.chunks))
		harness.pump(50)
		text = monitor.serial_buffer.get_text(*monitor.serial_buffer.get_bounds(), True)
		self.assertEqual(text, expected)

	def test_serial_monitor_shows_all_characters(self):
		for chunks, expected in (((b'20\xc2', b'\xb0C'), '20°C'),
								(('28°C, 30µs'.encode(),), '28°C, 30µs'),
								((b'one\r', b'\ntwo\r\n', b'three'), 'one\ntwo\nthree')):
			with self.subTest(chunks = chunks):
				monitor = self.serial_monitor()
				self.assert_received(monitor, chunks, expected)
				self.assertEqual(monitor.serial_buffer.get_line_count(), expected.count('\n') + 1)
				monitor.destroy()
		self.assertEqual(harness.callback_errors, [])

	def test_serial_monitor_survives_a_wrong_baud_rate(self):
		monitor = self.serial_monitor()
		self.assert_received(monitor, [b'\xff\x00\x80 a', b'b\xfe', b'c\xe2\x82'], '\ufffd\ufffd\ufffd ab\ufffdc')
		# half a character from before does not end up in the new text
		monitor.serial_buffer.set_text('')
		monitor.builder.get_object('comboboxtext3').set_active_id('9600')
		self.assert_received(monitor, [b'\xac correct'], '\ufffd correct')
		self.assertEqual(harness.callback_errors, [])


	def start_upload(self):
		"returns when the fake upload runs"
		self.select_board()
		self.gui.com_port = harness.FAKE_PORT
		self.gui.code_compiled = True
		harness.set_delay(0.5)
		self.gui.upload_clicked(None)
		self.assertTrue(pump_until(lambda: calls('upload')))

	def finish_upload(self):
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))
		self.assertEqual(len(calls('finished')), 1)
		self.assertEqual(self.status(), 'Successful')
		self.assertEqual(harness.callback_errors, [])

	def test_upload_has_the_port_for_itself(self):
		monitor = self.serial_monitor()
		first = monitor.ser
		self.start_upload()
		self.assertFalse(first.is_open)
		monitor.builder.get_object('comboboxtext3').set_active_id('9600')
		self.gui.serial_monitor_button_clicked(None)
		harness.pump(50)
		self.assertEqual(harness.opened_ports, [harness.FAKE_PORT])
		self.finish_upload()
		self.assertEqual(harness.opened_ports, [harness.FAKE_PORT] * 2)
		self.assertEqual((monitor.ser.is_open, monitor.ser.baudrate), (True, '9600'))
		self.assert_received(monitor, [b'hello'], 'hello')

	def test_serial_monitor_does_not_open_during_an_upload(self):
		self.start_upload()
		self.gui.serial_monitor_button_clicked(None)
		self.assertIsNone(self.gui.serial_instance)
		self.assertEqual(self.status(), 'Wait until the current operation has finished')
		self.finish_upload()
		self.assertEqual(harness.opened_ports, [])
		self.serial_monitor()
		self.assertEqual(harness.opened_ports, [harness.FAKE_PORT])

	def test_serial_monitor_closed_during_an_upload_stays_closed(self):
		monitor = self.serial_monitor()
		self.start_upload()
		monitor.window.close()
		self.finish_upload()
		self.assertIsNone(self.gui.serial_instance)
		self.assertEqual(harness.opened_ports, [harness.FAKE_PORT])

	def test_port_that_is_gone_after_an_upload_is_reported(self):
		self.serial_monitor()
		self.start_upload()
		harness.broken_ports.append(harness.FAKE_PORT)
		self.finish_upload()
		self.assertEqual(harness.messages, ['could not open port ' + harness.FAKE_PORT])
		self.assertIsNone(self.gui.serial_instance)
		harness.broken_ports.clear()
		self.assertTrue(self.serial_monitor().ser.is_open)

	def test_changing_the_baud_rate(self):
		monitor = self.serial_monitor()
		first = monitor.ser
		monitor.builder.get_object('comboboxtext3').set_active_id('38400')
		self.assertEqual((first.is_open, monitor.ser.is_open, monitor.ser.baudrate), (False, True, '38400'))
		harness.broken_ports.append(harness.FAKE_PORT)
		monitor.builder.get_object('comboboxtext3').set_active_id('9600')
		self.assertEqual(harness.messages, ['could not open port ' + harness.FAKE_PORT])
		self.assertIsNone(self.gui.serial_instance)
		self.assertEqual(harness.callback_errors, [])

	def unplug(self, monitor):
		harness.broken_ports.append(harness.FAKE_PORT)
		bar = monitor.builder.get_object('connection_bar')
		self.assertFalse(bar.get_visible())
		self.assertTrue(pump_until(bar.get_visible))
		harness.pump(50)
		harness.broken_ports.clear()
		return bar

	def test_unplugging_the_arduino_keeps_the_received_text(self):
		monitor = self.serial_monitor()
		get = monitor.builder.get_object
		text = ''.join('line %d\n' % i for i in range(200)) + 'last words'
		self.assert_received(monitor, [text.encode()], text)
		self.unplug(monitor)
		self.assertIn('Lost the connection to %s: [Errno 5]' % harness.FAKE_PORT, get('connection_label').get_text())
		self.assertFalse(monitor.ser.is_open)
		self.assertFalse(get('comboboxtext3').get_sensitive())
		# a dialog would block the window, and the end of the text is still visible
		self.assertEqual(harness.messages, [])
		self.assertIsNone(Gtk.grab_get_current())
		position = get('scrolledwindow3').get_vadjustment()
		self.assertTrue(pump_until(lambda:
			position.get_value() == position.get_upper() - position.get_page_size(), 1000))
		harness.press(get('textview1'), 'a', Gdk.ModifierType.CONTROL_MASK)
		harness.press(get('textview1'), 'c', Gdk.ModifierType.CONTROL_MASK)
		self.assertEqual(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text(), text)
		# plugged in again
		monitor.window.close()
		harness.pump(50)
		self.assertIsNone(self.gui.serial_instance)
		self.assert_received(self.serial_monitor(), [b'hello'], 'hello')
		self.assertEqual(harness.callback_errors, [])

	def test_unplugged_serial_monitor_connects_after_an_upload(self):
		monitor = self.serial_monitor()
		bar = self.unplug(monitor)
		self.start_upload()
		self.assertFalse(bar.get_visible())
		self.finish_upload()
		self.assertTrue(monitor.builder.get_object('comboboxtext3').get_sensitive())
		self.assert_received(monitor, [b'hello'], 'hello')


class Menus(GuiTestCase):
	def test_every_menu_item_does_something(self):
		idle = []
		def check(menu):
			for item in menu.get_children():
				self.assertTrue(item.get_visible() and item.get_sensitive(), item.get_label())
				if item.get_submenu():
					check(item.get_submenu())
				elif item.get_label() and not harness.has_handler(item):
					idle.append(item.get_label())
		check(self.get('menubar1'))
		self.assertEqual(idle, [])

	def change_preferences(self, **folders):
		self.get('menuitem7').activate()
		window, = [window for window in harness.Gtk.Window.list_toplevels() 
							if window.get_title() == 'Preferences' and window.get_visible()]
		dialog = window.get_child()
		choosers, buttons = [], []
		def collect(widget):
			if isinstance(widget, harness.Gtk.FileChooserButton):
				choosers.append(widget)
			elif isinstance(widget, harness.Gtk.Button):
				buttons.append(widget)
			elif isinstance(widget, harness.Gtk.Container):
				widget.foreach(collect)
		collect(dialog)
		for chooser in choosers:
			name = harness.Gtk.Buildable.get_name(chooser).split('_')[0]
			if name in folders:
				chooser.set_filename(folders[name])
				self.assertTrue(pump_until(lambda: chooser.get_filename() == folders[name]))
		save, = [button for button in buttons if button.get_label() == 'gtk-save']
		save.clicked()

	def restore_preferences(self):
		with open('preferences.ini') as f:
			content = f.read()
		def restore():
			with open('preferences.ini', 'w') as f:
				f.write(content)
		self.addCleanup(restore)

	def test_preferences_change_the_sketches_folder(self):
		self.restore_preferences()
		self.select_board()
		folder = os.path.join(harness.SANDBOX, 'other')
		os.makedirs(folder, exist_ok = True)
		open(folder + '/x.gremlin', 'w').close()
		self.change_preferences(filepath = folder)
		labels = lambda: [item.get_label() for item in self.get('menu5').get_children()]
		pump_until(lambda: labels() == ['x'])
		self.assertEqual(labels(), ['x'])
		self.assertEqual(self.gui.board_tag, 'arduino:avr:uno')
		with open('preferences.ini') as f:
			self.assertEqual(f.read(), '[paths]\ntoolpath = %s\nfilepath = %s\n\n' % (harness.TOOLS, folder))

	def test_preferences_change_the_arduino_folder(self):
		self.restore_preferences()
		self.select_board()
		empty = os.path.join(harness.SANDBOX, 'empty')
		os.makedirs(empty, exist_ok = True)
		self.change_preferences(toolpath = empty)
		self.assertIn('Edit > Preferences', harness.messages[0])
		self.assertEqual(len(self.get('arduino_store')), 0)
		self.assertIsNone(self.gui.board_tag)
		self.assertTrue(os.path.isdir(self.gui.work_dir + '/sketch'))
		self.change_preferences(toolpath = harness.TOOLS)
		self.assertEqual(len(self.get('arduino_store')), 1)
		self.assertEqual(len(harness.messages), 1)

	def test_selected_board_stays_when_the_new_folder_has_it(self):
		self.restore_preferences()
		self.select_board()
		copy = os.path.join(harness.SANDBOX, 'copy')
		if not os.path.exists(copy):
			os.symlink(harness.TOOLS, copy)
		self.change_preferences(toolpath = copy)
		self.assertEqual(self.gui.board_tag, 'arduino:avr:uno')
		self.assertEqual(self.gui.exe, copy + '/arduino-cli')

	def test_every_window_has_its_own_work_folder(self):
		other = gremlin.GUI()
		self.addCleanup(other.window.destroy)
		self.addCleanup(shutil.rmtree, other.work_dir)
		first = self.gui.work_dir
		self.select_board()		# this makes a new folder
		folders = [first, self.gui.work_dir, other.work_dir]
		self.assertEqual(len(set(folders)), 3)
		for folder in folders:
			self.assertTrue(folder.startswith(harness.SANDBOX + '/gremlin-'), folder)
		self.assertEqual([os.path.isdir(folder + '/sketch') for folder in folders], [False, True, True])

	def test_preferences_wait_for_a_running_program(self):
		self.select_board()
		self.gui.compile_clicked(None)
		self.gui.preferences_activated(None)
		self.assertEqual(harness.messages, ['Wait until the current operation has finished'])
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))

	def test_first_start_without_preferences_or_arduino_cli(self):
		self.restore_preferences()
		os.remove('preferences.ini')
		with mock.patch.dict(os.environ, HOME = '/nonexistent'):
			gui = gremlin.GUI()
		self.addCleanup(gui.window.destroy)
		self.addCleanup(shutil.rmtree, gui.work_dir)
		self.assertEqual(len(harness.messages), 1)
		self.assertIn('/nonexistent/arduino/arduino-cli', harness.messages[0])
		self.assertFalse(os.path.exists('preferences.ini'))

	def test_sketches_and_examples_open_in_a_new_window(self):
		cases = (
				('menu5', 'sketches/Pump/v2/timer.gremlin', ['Pump', 'v2', 'timer']),
				('menu6', 'tools/examples/01.Basics/Blink/Blink.ino', ['01.Basics', 'Blink', 'Blink.ino']))
		for menu, path, labels in cases:
			path = os.path.join(harness.SANDBOX, path)
			os.makedirs(os.path.dirname(path), exist_ok = True)
			open(path, 'w').close()
		self.gui.populate_sketch_menus()
		for menu, path, labels in cases:
			with self.subTest(menu = menu):
				menu = self.get(menu)
				self.assertTrue(pump_until(lambda: [item.get_label() for item in menu.get_children()] == labels[:1]))
				for label in labels:
					item, = [item for item in menu.get_children() if item.get_label() == label]
					menu = item.get_submenu()
				with mock.patch.object(gremlin.subprocess, 'Popen') as popen:
					item.activate()
				program, file_ = popen.call_args[0][0]
				self.assertEqual(file_, os.path.join(harness.SANDBOX, path))
				with open(program) as f:
					self.assertTrue(f.readline().startswith('#!'))

	def test_menu_without_sketches_says_so(self):
		self.gui.folder_path = '/nonexistent'
		self.gui.populate_sketch_menus()
		labels = lambda: [item.get_label() for item in self.get('menu5').get_children()]
		pump_until(lambda: labels() == ['No sketches in /nonexistent'])
		self.assertEqual(labels(), ['No sketches in /nonexistent'])

	def test_programmer_menu(self):
		self.select_board()
		for item, programmer in (('radiomenuitem1', 'usbtinyisp'), ('radiomenuitem2', 'avrispmkii')):
			self.get(item).activate()
			self.wait_for_exit(self.gui.terminal, self.gui.burn_bootloader_activated, None)
			self.assertEqual(calls()[-1], 
				'arduino-cli burn-bootloader -b arduino:avr:uno -P ' + programmer)
		self.get('menuitem15').activate()
		self.assertTrue(pump_until(lambda: len(calls()) == 4))
		self.assertEqual(calls()[-1], 'arduino-cli upload -v -b arduino:avr:uno '
									'-P avrispmkii ./sketch/sketch.ino')

	def window_text(self, title):
		"text in the window with this title"
		window, = [window for window in harness.Gtk.Window.list_toplevels() 
										if window.get_title() == title and window.get_visible()]
		self.addCleanup(window.destroy)
		texts = []
		def collect(widget):
			if isinstance(widget, harness.Gtk.TextView):
				texts.append(widget.get_buffer().get_text(*widget.get_buffer().get_bounds(), True))
			elif isinstance(widget, harness.Gtk.Container):
				widget.foreach(collect)
		collect(window)
		return texts[0]

	def test_view_log(self):
		import view_log
		self.addCleanup(lambda: os.path.exists('log.txt') and os.remove('log.txt'))
		log = view_log.ViewLogGUI()
		self.addCleanup(log.window.destroy)
		text = lambda: view_log.builder.get_object('textbuffer1').get_property('text')
		log.focus(None, None)
		self.assertIn('There is no log', text())
		with open('log.txt', 'w') as f:
			f.write('some output')
		log.focus(None, None)
		self.assertEqual(text(), 'some output')

	def test_view_parsed_code(self):
		self.gui.source_buffer.set_text('void loop():\n\tx()')
		self.get('menuitem3').activate()
		self.assertEqual(self.window_text('Parsed code'), 'void loop() {\n\tx(); }\n')
		self.get('radiobutton1').set_active(True)	# Arduino
		self.get('menuitem3').activate()
		status = self.get('statusbar1').get_message_area().get_children()[0].get_text()
		self.assertEqual(status, 'Arduino code is not parsed, only Gremlin code')

	def test_edit_menu_changes_the_code(self):
		buffer_ = self.gui.source_buffer
		text = lambda: buffer_.get_text(*buffer_.get_bounds(), True)
		buffer_.set_text('one two')
		buffer_.select_range(buffer_.get_iter_at_offset(0), buffer_.get_iter_at_offset(4))
		self.get('imagemenuitem6').activate()	# cut
		self.assertEqual(text(), 'two')
		buffer_.place_cursor(buffer_.get_end_iter())
		self.get('imagemenuitem8').activate()	# paste
		pump_until(lambda: text() == 'twoone ')
		self.assertEqual(text(), 'twoone ')
		buffer_.select_range(*buffer_.get_bounds())
		self.get('imagemenuitem7').activate()	# copy
		self.get('imagemenuitem9').activate()	# delete
		self.assertEqual(text(), '')
		self.get('imagemenuitem8').activate()
		pump_until(lambda: text() == 'twoone ')
		self.assertEqual(text(), 'twoone ')

	def test_edit_menu_uses_the_focused_entry(self):
		entry = self.get('searchentry1')
		self.get('grid1').set_visible(True)
		entry.set_text('find me')
		entry.grab_focus()
		entry.select_region(0, 5)
		code = self.gui.source_buffer.get_char_count()
		self.get('imagemenuitem9').activate()
		self.assertEqual(entry.get_text(), 'me')
		self.assertEqual(self.gui.source_buffer.get_char_count(), code)


class Closing(GuiTestCase):
	"closing a window stops the program in its terminal"
	def start_slow_write(self):
		harness.set_delay(0.5)
		window = self.chip_window()
		window.builder.get_object('flash_buffer').set_text(':00000001FF')
		window.write_flash_clicked(None)
		self.assertTrue(pump_until(calls))
		return window

	def test_keep_waiting_lets_the_write_finish(self):
		window = self.start_slow_write()
		harness.answer_dialog('Keep waiting')
		window.window.close()
		self.assertTrue(pump_until(lambda: harness.messages))
		self.assertEqual(harness.messages, ['Success'])
		self.assertEqual(calls()[-1], 'finished')
		self.assertTrue(window.window.get_visible())

	def test_close_anyway_stops_the_write(self):
		window = self.start_slow_write()
		harness.answer_dialog('Close anyway')
		window.window.close()
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))
		self.assertTrue(self.get('arduino_combo').get_sensitive())
		self.assertFalse(pump_until(lambda: calls('finished'), 1000))
		self.assertEqual(harness.messages + harness.callback_errors, [])

	def test_idle_chip_window_closes_without_a_question(self):
		window = self.chip_window()
		closed = []
		window.window.connect('destroy', closed.append)
		with mock.patch.object(self.gui, 'confirm_stop') as confirm_stop:
			window.window.close()
			self.assertTrue(pump_until(lambda: closed))
		confirm_stop.assert_not_called()

	def test_main_window_asks_when_a_chip_is_being_written(self):
		self.start_slow_write()
		with mock.patch.object(gremlin.Gtk, 'main_quit') as main_quit:
			harness.answer_dialog('Keep waiting')
			self.assertTrue(self.gui.delete_event(self.gui.window))
			main_quit.assert_not_called()
			harness.answer_dialog('Close anyway')
			self.gui.delete_event(self.gui.window)
			main_quit.assert_called_once()

	def test_buttons_of_the_write_question(self):
		window = self.chip_window()
		for label, expected in (('Cancel', False), ('Write chip', True)):
			harness.answer_dialog(label)
			self.assertIs(harness.real_ask(window, 'Write?', 'Write chip'), expected)


class ChipWindow(GuiTestCase):
	def chip_window(self, chip = 'ATmega328P'):
		window = super().chip_window(chip)
		for name in ('flash_buffer', 'eeprom_buffer'):
			window.builder.get_object(name).set_text(':00000001FF')
		return window

	def type_chip(self, window, text, key = None):
		self.type_in(window.builder.get_object('chip_entry'), text, key)

	def assert_chip_box(self, window, *expected):
		"check the text in the box, whether it is red, and the selected chip"
		self.assert_box(window.builder.get_object('chip_entry'), lambda: window.chip_id, *expected)

	def test_typing_does_not_select_a_chip(self):
		window = self.chip_window()
		window.builder.get_object('lf0').set_active(False)
		fuses = window.get_fuses_cmd()
		for text in ('ATmega3', 'ATmega32', 'ATmega8', 'ATmega88', ''):
			self.type_chip(window, text)
			self.assert_chip_box(window, text, False, 'ATmega328P')
			self.assertEqual(window.get_fuses_cmd(), fuses)
		self.assertEqual(harness.messages, [])

	def test_chip_suggestions(self):
		window = self.chip_window(None)
		completion = window.builder.get_object('chip_completion')
		# text-column in the .ui file does not add one, the rows would be blank
		self.assertEqual(len(completion.get_cells()), 1)
		for text, expected in (('328', ['ATmega328P']), ('tiny8', ['ATtiny85']), ('xyz', []),
								('atmega8', ['ATmega8', 'ATmega88', 'ATmega8515', 'ATmega8535'])):
			self.assertEqual([row[0] for row in completion.get_model()
							if window.chip_box.is_match(completion, text, row.iter)], expected)
		model = completion.get_model()
		row, = [row.iter for row in model if row[0] == 'ATmega88']
		self.type_chip(window, '88')
		self.assertTrue(completion.emit('match-selected', model, row))
		self.assert_chip_box(window, 'ATmega88', False, 'ATmega88')
		self.assertEqual(window.fuse_bytes, ['efuse', 'hfuse', 'lfuse'])

	def test_enter_or_leaving_the_box_selects_the_typed_chip(self):
		for key in ('Enter', 'Tab'):
			for text, expected in (('atmega88', ('ATmega88', False, 'ATmega88')),
									(' 644', ('ATmega644P', False, 'ATmega644P')),
									('85', ('85', True, 'ATmega328P')),
									('xyz', ('xyz', True, 'ATmega328P')),
									('', ('ATmega328P', False, 'ATmega328P'))):
				with self.subTest(key = key, text = text):
					window = self.chip_window()
					self.type_chip(window, text, key)
					self.assert_chip_box(window, *expected)
		self.type_chip(window, 'xyz', 'Enter')
		self.type_chip(window, 'xy')
		self.assert_chip_box(window, 'xy', False, 'ATmega328P')
		self.assertEqual(harness.messages + harness.callback_errors, [])

	def test_typing_the_same_chip_again_keeps_the_fuses(self):
		window = self.chip_window()
		window.set_fuse_byte('lf', 8, 0x42)
		fuses = window.get_fuses_cmd()
		self.type_chip(window, 'atmega328p', 'Enter')
		self.assert_chip_box(window, 'ATmega328P', False, 'ATmega328P')
		self.assertEqual(window.get_fuses_cmd(), fuses)

	def test_nothing_runs_while_the_box_shows_another_chip(self):
		window = self.chip_window()
		window.file_name = os.path.join(harness.SANDBOX, 'other_chip.gcp')
		self.type_chip(window, 'ATmega88')
		operations = (window.write_chip_project_clicked, window.read_chip_project_clicked,
				window.write_flash_clicked, window.read_flash_clicked, window.verify_flash_clicked,
				window.write_eeprom_clicked, window.read_eeprom_clicked, window.verify_eeprom_clicked,
				window.write_fuses_clicked, window.read_fuses_clicked, window.verify_fuses_clicked,
				window.erase_chip_clicked, window.info_clicked,
				window.save_to_file_clicked, window.save_as_file_clicked)
		for operation in operations:
			with self.subTest(operation = operation.__name__):
				harness.messages.clear()
				operation(None)
				self.assertEqual(len(harness.messages), 1)
				self.assertIn("'ATmega88' is not the selected chip", harness.messages[0])
		pump_until(calls, 300)
		self.assertEqual(calls() + harness.questions, [])
		self.assertFalse(os.path.exists(window.file_name))

	def test_clicking_a_button_does_not_use_a_chip_that_was_only_typed(self):
		window = self.chip_window()
		button = window.builder.get_object('write_fuses_button')
		self.type_chip(window, 'ATmega88')
		harness.click(button)
		self.assertTrue(button.is_focus())
		self.assertEqual(len(harness.messages), 1)
		self.assert_chip_box(window, 'ATmega88', False, 'ATmega328P')
		pump_until(calls, 300)
		self.assertEqual(calls(), [])
		# other widgets do not write anything
		self.type_chip(window, 'ATmega88')
		harness.click(window.builder.get_object('batch_mode_button'))
		self.assert_chip_box(window, 'ATmega88', False, 'ATmega88')
		window.builder.get_object('batch_mode_button').set_active(False)
		self.wait_for_exit(window.terminal, harness.click, button)
		self.assertIn('-p ATmega88 ', calls()[0])

	def test_closing_the_window_while_typing_a_chip(self):
		window = self.chip_window()
		self.type_chip(window, 'ATmega8')
		window.window.close()
		harness.pump(100)
		self.assertFalse(window.window.get_visible())
		self.assertEqual(window.chip_id, 'ATmega328P')
		self.assertEqual(harness.messages + harness.callback_errors, [])

	def test_empty_eeprom_box_is_skipped_when_writing_the_whole_chip(self):
		window = self.chip_window()
		window.builder.get_object('eeprom_buffer').set_text('\n')
		self.wait_for_exit(window.terminal, window.write_chip_project_clicked, None)
		self.assertEqual([word.split(':')[0] for word in calls()[0].split() if ':' in word],
							['flash', 'efuse', 'lfuse', 'hfuse', 'lock'])
		self.assertIn('EEPROM box is empty and will be skipped', harness.questions[0])
		# the question is different when there is something to write
		window.builder.get_object('eeprom_buffer').set_text(':00000001FF')
		self.wait_for_exit(window.terminal, window.write_chip_project_clicked, None)
		self.assertEqual(len(harness.questions), 2)

	def test_empty_boxes_are_reported(self):
		window = self.chip_window()
		for name in ('flash_buffer', 'eeprom_buffer'):
			window.builder.get_object(name).set_text('')
		for operation in (window.write_flash_clicked, window.verify_flash_clicked, 
							window.write_chip_project_clicked):
			operation(None)
		for operation in (window.write_eeprom_clicked, window.verify_eeprom_clicked):
			operation(None)
		pump_until(calls, 300)
		self.assertEqual(calls(), [])
		self.assertEqual(harness.messages, ['The flash box is empty'] * 3 + ['The EEPROM box is empty'] * 2)

	def test_write_flash(self):
		window = self.chip_window()
		window.write_flash_clicked(None)
		pump_until(lambda: harness.messages)
		self.assertEqual(calls(), ['avrdude -p ATmega328P -cstk500v2 -Pusb '
									'-U flash:w:%s/flash.hex:a' % self.gui.work_dir])
		self.assertEqual(harness.messages, ['Success'])
		self.assertEqual(window.write_success_count, 1)

	def test_failed_write_is_reported_and_not_counted(self):
		window = self.chip_window()
		harness.set_exit_code(1)
		window.write_flash_clicked(None)
		pump_until(lambda: harness.messages)
		self.assertEqual(harness.messages, ['Write failed! Check output.'])
		self.assertEqual(window.write_success_count, 0)

	def test_nothing_runs_without_a_chip(self):
		self.chip_window(None).write_flash_clicked(None)
		pump_until(calls, 500)
		self.assertEqual(calls(), [])
		self.assertEqual(harness.messages, ['Select a chip first'])

	def test_only_one_operation_at_a_time(self):
		window = self.chip_window()
		window.write_flash_clicked(None)
		window.write_eeprom_clicked(None)
		pump_until(lambda: 'Success' in harness.messages)
		self.assertEqual(harness.messages, ['Wait until avrdude has finished', 'Success'])
		self.assertEqual(len(calls()), 1)

	def test_board_cannot_change_during_a_chip_operation(self):
		self.chip_window().write_flash_clicked(None)
		self.assertFalse(self.get('arduino_combo').get_sensitive())
		pump_until(lambda: harness.messages)
		self.assertTrue(self.get('arduino_combo').get_sensitive())

	def test_write_eeprom(self):
		self.chip_window().write_eeprom_clicked(None)
		pump_until(lambda: harness.messages)
		self.assertIn('-U eeprom:w:%s/eeprom.hex:a' % self.gui.work_dir, calls()[0])
		self.assertEqual(harness.messages, ['Success'])

	def test_chip_info(self):
		window = self.chip_window()
		self.wait_for_exit(window.terminal, window.info_clicked, None)
		self.assertEqual(calls('typed'), ['typed ' + command for command in 
							('part', 'sig', 'd efuse', 'd hfuse', 'd lfuse', 'quit')])
		self.assertEqual(harness.messages, [])

	def test_read_flash_as_first_action(self):
		window = self.chip_window()
		self.wait_for_exit(window.terminal, window.read_flash_clicked, None)
		self.assertEqual(window.get_hexcode_fom_flash_buffer(), 'flash\n')

	def test_read_flash_after_changing_the_board(self):
		window = self.chip_window()
		self.wait_for_exit(window.terminal, window.read_flash_clicked, None)
		self.select_board()
		self.wait_for_exit(window.terminal, window.read_flash_clicked, None)
		self.assertEqual(harness.messages + harness.callback_errors, [])

	def test_failed_read_keeps_the_text(self):
		window = self.chip_window()
		window.builder.get_object('flash_buffer').set_text('old')
		harness.set_exit_code(1)
		self.wait_for_exit(window.terminal, window.read_flash_clicked, None)
		self.assertEqual(window.get_hexcode_fom_flash_buffer(), 'old')
		self.assertEqual(harness.messages, ['Read failed! Check output in terminal.'])

	def test_writing_the_whole_chip_asks_once_for_the_same_fuses(self):
		window = self.chip_window()
		write = lambda: self.wait_for_exit(window.terminal, window.write_chip_project_clicked, None)
		write()
		self.assertEqual(harness.questions, ['Write flash, EEPROM, fuses and lock bits '
			'to ATmega328P?\n\nefuse 0xff\nlfuse 0x62\nhfuse 0xd9\nlock 0xff'])
		self.assertEqual([word.split(':')[0] for word in calls()[0].split() if ':' in word],
							['flash', 'eeprom', 'efuse', 'lfuse', 'hfuse', 'lock'])
		write()
		self.assertEqual(len(harness.questions), 1)
		window.builder.get_object('lk0').set_active(True)
		write()
		self.assertEqual(len(harness.questions), 2)

	def test_whole_chip_is_not_written_when_cancelled(self):
		window = self.chip_window()
		harness.answers.append(False)
		window.write_chip_project_clicked(None)
		pump_until(calls, 300)
		self.assertEqual(calls(), [])
		self.wait_for_exit(window.terminal, window.write_chip_project_clicked, None)
		self.assertEqual(len(harness.questions), 2)

	def test_writing_the_flash_warns_about_the_eeprom(self):
		window = self.chip_window()
		harness.answers.append(False)
		window.write_flash_clicked(None)
		self.assertEqual(harness.questions, ['Write the flash of ATmega328P?\nThis also '
			'erases the EEPROM, unless the EESAVE fuse is programmed.'])
		pump_until(calls, 300)
		self.assertEqual(calls(), [])
		self.wait_for_exit(window.terminal, window.write_flash_clicked, None)
		self.assertEqual(calls(), ['avrdude -p ATmega328P -cstk500v2 -Pusb '
									'-U flash:w:%s/flash.hex:a' % self.gui.work_dir])
		self.assertEqual(len(harness.questions), 2)
		# these do not erase anything else
		for operation in (window.write_eeprom_clicked, window.verify_flash_clicked):
			self.wait_for_exit(window.terminal, operation, None)
		self.assertEqual(len(harness.questions), 2)

	def test_erase_asks_first(self):
		window = self.chip_window()
		harness.answers.append(False)
		window.erase_chip_clicked(None)
		pump_until(calls, 300)
		self.assertEqual(calls(), [])
		self.wait_for_exit(window.terminal, window.erase_chip_clicked, None)
		self.assertEqual(calls(), ['avrdude -p ATmega328P -cstk500v2 -Pusb -e'])
		self.assertEqual(harness.messages, ['Success'])


class BatchMode(GuiTestCase):
	CHIP_PASSES = (0, 0)			# exit codes of detecting and writing it
	CHIP_FAILS = (0, 1)
	REMOVED = (1, 1, 1)

	def batch_window(self, *exit_codes, chip = 'ATmega328P', eeprom = ':00000001FF'):
		window = self.chip_window(chip)
		window.builder.get_object('flash_buffer').set_text(':00000001FF')
		window.builder.get_object('eeprom_buffer').set_text(eeprom)
		window.builder.get_object('batch_mode_button').set_active(True)
		harness.set_exit_code(*exit_codes or (*self.CHIP_PASSES, *self.REMOVED))
		return window

	def buttons(self, window):
		get = window.builder.get_object
		return (get('chip_write_button').get_label(), get('chip_read_button').get_sensitive(),
					get('batch_mode_button').get_sensitive())

	def start(self, window, writes = 1):
		"click Write batch and wait for the start of this many writes"
		window.builder.get_object('chip_write_button').clicked()
		self.assertTrue(pump_until(lambda: len(calls(':w:')) == writes, 15000), calls())

	def stop(self, window):
		window.builder.get_object('chip_write_button').clicked()
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))

	def test_buttons_in_each_mode(self):
		window = self.chip_window()
		self.assertEqual(self.buttons(window), ('_Write (F3)', True, True))
		window = self.batch_window()
		self.assertEqual(self.buttons(window), ('_Write batch (F3)', False, True))
		self.start(window)
		self.assertEqual(self.buttons(window), ('_Stop batch (F3)', False, False))
		self.stop(window)
		self.assertEqual(self.buttons(window), ('_Write batch (F3)', False, True))
		window.builder.get_object('batch_mode_button').set_active(False)
		self.assertEqual(self.buttons(window), ('_Write (F3)', True, True))

	def test_only_successful_writes_are_counted(self):
		window = self.batch_window(1, *self.CHIP_PASSES, *self.REMOVED, *self.CHIP_FAILS,
									*self.REMOVED, *self.CHIP_PASSES, *self.REMOVED)
		self.start(window, 3)
		self.stop(window)
		self.assertEqual(window.write_success_count, 2)
		self.assertEqual(window.builder.get_object('write_success_count').get_label(), '2')
		self.assertEqual(harness.messages + harness.callback_errors, [])

	def test_batch_writes_the_same_as_a_single_write(self):
		for chip, eeprom, memories in (
				('ATmega328P', ':00000001FF', ['flash', 'eeprom', 'efuse', 'lfuse', 'hfuse', 'lock']),
				('ATmega328P', '', ['flash', 'efuse', 'lfuse', 'hfuse', 'lock']),
				('ATtiny12', '', ['flash', 'fuse', 'lock'])):
			with self.subTest(chip = chip, eeprom = eeprom):
				open(harness.CALLS, 'w').close()
				window = self.batch_window(chip = chip, eeprom = eeprom)
				self.start(window)
				folder = window.work_dir
				self.stop(window)
				self.assertFalse(os.path.exists(folder))
				window.builder.get_object('batch_mode_button').set_active(False)
				harness.set_exit_code(0)
				self.wait_for_exit(window.terminal, window.write_chip_project_clicked, None)
				batch, single = [line[line.index(' -U '):] for line in calls(':w:')]
				self.assertNotEqual(folder, window.work_dir)
				self.assertEqual(batch.replace(folder, window.work_dir), single)
				self.assertEqual([word.split(':')[0] for word in single.split() if ':' in word], memories)
				self.assertIn('-c stk500v2 -P usb -p %s ' % chip, calls(':w:')[0])

	def test_batch_asks_every_time(self):
		window = self.batch_window()
		harness.answers.append(False)
		window.write_chip_project_clicked(None)
		pump_until(calls, 500)
		self.assertEqual(calls(), [])
		self.assertEqual(self.buttons(window), ('_Write batch (F3)', False, True))
		self.start(window)
		self.stop(window)
		harness.set_exit_code(*self.CHIP_PASSES, *self.REMOVED)
		self.start(window, 2)
		self.stop(window)
		self.assertEqual(harness.questions, ['Write flash, EEPROM, fuses and lock bits to '
			'every ATmega328P put in the socket?\nEach chip is erased first, including one '
			'that is in the socket now.\n\nefuse 0xff\nlfuse 0x62\nhfuse 0xd9\nlock 0xff'] * 3)

	def test_nothing_runs_with_missing_or_wrong_data(self):
		for chip, name, text, message in (
				(None, 'flash_buffer', ':00000001FF', 'Select a chip first'),
				('ATmega328P', 'flash_buffer', '', 'The flash box is empty'),
				('ATmega328P', 'lfuse_entry', '0x162', '0x162 is not between 0x00 and 0xff')):
			with self.subTest(message = message):
				window = self.batch_window(chip = chip)
				window.builder.get_object(name).set_text(text)
				window.write_chip_project_clicked(None)
				self.assertEqual(harness.messages, [message])
				self.assertEqual(self.buttons(window), ('_Write batch (F3)', False, True))
		pump_until(calls, 500)
		self.assertEqual(calls() + harness.questions, [])

	def test_flash_and_eeprom_buttons_write_one_chip(self):
		window = self.batch_window(0)
		for operation in (window.write_flash_clicked, window.write_eeprom_clicked):
			self.wait_for_exit(window.terminal, operation, None)
		self.assertEqual(len(calls()), 2)
		self.assertEqual(window.write_success_count, 2)
		self.start(window, 3)
		window.write_flash_clicked(None)
		self.assertEqual(harness.messages[-1], 'Wait until avrdude has finished')
		self.stop(window)

	def test_stop_finishes_the_chip(self):
		window = self.batch_window(0)
		harness.set_delay(1)
		self.start(window)
		self.assertEqual(len(calls('finished')), 1)		# only the detection
		self.stop(window)
		self.assertEqual(calls()[-1], 'finished')
		self.assertEqual((len(calls(':w:')), window.write_success_count), (1, 1))
		self.assertEqual(harness.messages, [])

	def test_closing_finishes_the_chip(self):
		harness.set_delay(1)
		window = self.batch_window(0)
		self.start(window)
		harness.answer_dialog('Close anyway')
		window.window.close()
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))
		self.assertEqual(len(calls('finished')), 1)
		def log():
			with open(window.work_dir + '/batch.log') as f:
				return f.read()
		self.assertTrue(pump_until(lambda: '"done"' in log()), log())
		self.assertEqual(calls()[-1], 'finished')
		count = len(calls())
		pump_until(lambda: len(calls()) > count, 1500)
		self.assertEqual(len(calls()), count)
		self.assertEqual(harness.messages + harness.callback_errors, [])

	def test_batch_can_be_stopped_while_typing_a_chip(self):
		window = self.batch_window()
		self.start(window)
		window.builder.get_object('chip_entry').set_text('ATmega8')
		self.stop(window)
		self.assertEqual((harness.messages, window.write_success_count), ([], 1))

	def test_other_chip_window_does_not_change_the_batch(self):
		window = self.batch_window()
		self.start(window)
		path = calls(':w:')[0].split('flash:w:')[1].split(':')[0]
		other = self.chip_window()
		other.builder.get_object('flash_buffer').set_text('something else')
		window.builder.get_object('flash_buffer').set_text('edited')
		harness.set_exit_code(1)
		self.wait_for_exit(other.terminal, other.write_flash_clicked, None)
		with open(path) as f:
			self.assertEqual(f.read(), ':00000001FF')
		self.stop(window)

	def test_batch_that_breaks_off_is_reported(self):
		window = self.batch_window()
		with mock.patch.object(harness.chip_utils.sys, 'executable', '/missing/python'):
			window.write_chip_project_clicked(None)
			self.assertTrue(pump_until(lambda: harness.messages))
		self.assertIn('/missing/python', harness.messages[0])
		self.assertEqual(self.buttons(window), ('_Write batch (F3)', False, True))
		# the script ends by itself when avrdude is not there
		run = harness._real_run
		with mock.patch.object(harness, '_real_run', lambda self, cmd, *args:
								run(self, cmd.replace('tools/avrdude', 'tools/missing'), *args)):
			window.write_chip_project_clicked(None)
			self.assertTrue(pump_until(lambda: len(harness.messages) == 2))
		self.assertEqual(harness.messages[1], 'Batch stopped! Check output.')
		self.assertEqual(window.write_success_count, 0)
		self.assertEqual(self.buttons(window), ('_Write batch (F3)', False, True))


class Terminals(GuiTestCase):
	CONTROL = Gdk.ModifierType.CONTROL_MASK
	SHIFT = Gdk.ModifierType.SHIFT_MASK

	def setUp(self):
		super().setUp()
		self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
		self.clipboard.set_text('old', -1)

	def write_flash(self):
		"start to write a chip, returns the terminal"
		window = self.chip_window()
		window.builder.get_object('flash_buffer').set_text(':00000001FF')
		harness.set_delay(1)
		window.write_flash_clicked(None)
		self.assertTrue(pump_until(calls))
		window.terminal.feed(b'avrdude: 6 bytes written')
		harness.pump(100)
		return window.terminal

	def test_terminal_covers_the_width_of_the_main_window(self):
		harness.pump(100)
		terminal = self.gui.terminal
		self.assertGreater(terminal.get_allocated_width(), self.gui.window.get_allocated_width() - 30)
		self.assertGreaterEqual(terminal.get_column_count(), 80)
		self.assertGreater(terminal.get_row_count(), 4)

	def test_everything_beside_the_code_stays_visible(self):
		window = self.gui.window
		for height in (700, 1):		# the default, and as small as possible
			window.resize(700, height)
			harness.pump(200)
			bottom = self.gui.terminal.translate_coordinates(window, 0, 0)[1]
			self.assertGreater(self.gui.terminal.get_row_count(), 4)
			for widget in self.get('box4').get_children():
				with self.subTest(height = window.get_size()[1], widget = Gtk.Buildable.get_name(widget)):
					top = widget.translate_coordinates(window, 0, 0)[1]
					self.assertGreaterEqual(top, 0)
					self.assertLessEqual(top + widget.get_allocated_height(), bottom)
		self.assertLess(window.get_size()[1], 600)

	def test_copy_with_the_keyboard(self):
		for terminal in (self.gui.terminal, self.chip_window().terminal):
			for modifiers in (self.CONTROL, self.CONTROL | self.SHIFT):
				with self.subTest(modifiers = modifiers):
					self.clipboard.set_text('old', -1)
					terminal.feed(b'Error: 28\xc2\xb0C')
					harness.pump(100)
					terminal.select_all()
					harness.press(terminal, 'c', modifiers)
					self.assertIn('Error: 28°C', self.clipboard.wait_for_text())

	def test_copy_with_the_menu(self):
		terminal = self.gui.terminal
		terminal.feed(b'some output')
		harness.pump(100)
		copy, select_all = terminal.menu.get_children()
		harness.right_click(terminal)
		self.assertTrue(terminal.menu.get_visible())
		self.assertFalse(copy.get_sensitive())
		select_all.activate()
		terminal.menu.popdown()
		harness.right_click(terminal)
		self.assertTrue(copy.get_sensitive())
		copy.activate()
		terminal.menu.popdown()
		self.assertIn('some output', self.clipboard.wait_for_text())

	def test_copying_does_not_interrupt_a_chip_that_is_written(self):
		terminal = self.write_flash()
		harness.press(terminal, 'c', self.CONTROL | self.SHIFT)		# nothing is selected
		self.assertEqual(self.clipboard.wait_for_text(), 'old')
		terminal.select_all()
		harness.press(terminal, 'c', self.CONTROL)
		self.assertIn('6 bytes written', self.clipboard.wait_for_text())
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))
		self.assertEqual(calls()[-1], 'finished')
		self.assertEqual(harness.messages, ['Success'])

	def test_control_c_without_a_selection_still_interrupts(self):
		terminal = self.write_flash()
		harness.press(terminal, 'c', self.CONTROL)
		self.assertTrue(pump_until(lambda: not self.gui.running_windows))
		self.assertEqual(calls('finished'), [])
		self.assertEqual(harness.messages, ['Write failed! Check output.'])


class ChipFuses(GuiTestCase):
	def test_factory_fuses_of_atmega328p(self):
		self.assertEqual(self.chip_window().get_fuses_cmd().split()[1::2],
			['efuse:w:0xff:m', 'lfuse:w:0x62:m', 'hfuse:w:0xd9:m', 'lock:w:0xff:m'])

	def test_every_chip_can_be_selected(self):
		"without an error, and with the brown-out level of its datasheet"
		window = self.chip_window(None)
		get = window.builder.get_object
		# table "BODLEVEL Fuse Coding" of the datasheets, for example 21-7 of
		# ATtiny25/45/85 and 31-6 of ATmega640. Other values are reserved
		levels = {'111': 'disabled', '110': '1.8V', '101': '2.7V', '100': '4.3V'}
		# chips with BODEN, by BODLEVEL: table "Reset Characteristics"
		low_and_high = {'ATmega8': ('4.0V', '2.6V'), 'ATmega128': ('4.0V', '2.6V'), 'ATtiny12': ('2.7V', '1.8V')}
		without_clock = 0
		chips = [row[0] for row in get('chip_store')]
		self.assertEqual(len(chips), 33)
		for chip in chips:
			get('chip_combo').set_active_id(chip)
			fuses = {get(prefix + str(bit)).get_label(): get(prefix + str(bit))
					for prefix in ('ef', 'hf', 'lf') for bit in range(8)}
			names = [name for name in ('BODEN', 'BODLEVEL', 'BODLEVEL2', 'BODLEVEL1', 'BODLEVEL0') if name in fuses]
			for bits in itertools.product('10', repeat = len(names)):
				bits = ''.join(bits)
				if 'BODEN' in names:
					expected = 'disabled' if bits[0] == '1' else low_and_high.get(chip, ('4.0V', '2.7V'))[int(bits[1])]
				elif chip == 'ATmega162' and bits == '011':		# table 19
					expected = '2.3V'
				else:
					expected = levels.get(bits.rjust(3, '1'), 'BOD setting not found!')
				for name, bit in zip(names, bits):
					fuses[name].set_active(bit == '0')
				with self.subTest(chip = chip, fuses = names, bits = bits):
					self.assertEqual(get('bod_detection_label').get_label().split(' (')[0], expected)
			known = len(get('clock_store')) > 0
			with self.subTest(chip = chip):
				self.assertIn(' -p %s ' % chip, window.main_cmd)
				self.assertEqual(get('clock_combo').get_sensitive(), known)
				self.assertEqual(get('clock_combo').get_tooltip_text() is None, known)
			without_clock += not known
		self.assertEqual(without_clock, 20)
		self.assertEqual(harness.messages, [])
		self.assertEqual(harness.callback_errors, [])

	def type_fuses(self, window, **values):
		for name, text in values.items():
			window.builder.get_object(name + '_entry').set_text(text)

	def test_typed_fuse_values_are_written_without_pressing_enter(self):
		window = self.chip_window()
		self.type_fuses(window, lfuse = '0x42', hfuse = 'd1', lk_fuse = '0x0f')
		self.wait_for_exit(window.terminal, window.write_fuses_clicked, None)
		self.assertEqual(calls()[0].split()[-7::2],
			['efuse:w:0xff:m', 'lfuse:w:0x42:m', 'hfuse:w:0xd1:m', 'lock:w:0xcf:m'])
		# unused lock bits are always written as 1, and that is shown
		self.assertEqual(window.builder.get_object('lk_fuse_entry').get_text(), '0xcf')

	def test_invalid_fuse_values_stop_every_operation(self):
		window = self.chip_window()
		for text in ('0x142', '-1', 'zz', ''):
			for operation in (window.write_fuses_clicked, window.verify_fuses_clicked, 
								window.write_chip_project_clicked):
				self.type_fuses(window, lfuse = text)
				operation(None)
		pump_until(calls, 300)
		self.assertEqual(calls(), [])
		self.assertEqual(len(harness.messages), 12)
		self.assertEqual(window.get_fuse_byte('lf', 8), 0x62)

	def test_saved_file_has_the_typed_fuses(self):
		window = self.chip_window()
		window.file_name = os.path.join(harness.SANDBOX, 'project.gcp')
		window.builder.get_object('flash_buffer').set_text(':0100000001FE\n:00000001FF\n')
		self.type_fuses(window, lfuse = '42')
		window.save_to_file()
		self.assertEqual(harness.messages, [])
		window = self.chip_window('ATmega8')
		dialog = mock.Mock()
		dialog.run.return_value = gremlin.Gtk.ResponseType.ACCEPT
		dialog.get_filename.return_value = os.path.join(harness.SANDBOX, 'project.gcp')
		get_object = window.builder.get_object
		window.builder = mock.Mock()
		window.builder.get_object = lambda name: dialog if name == 'file_open_dialog' else get_object(name)
		window.load_from_file_clicked(None)
		self.assertEqual(harness.messages, [])
		self.assertEqual(window.chip_id, 'ATmega328P')
		self.assertEqual(window.get_fuses_cmd().split()[1::2],
			['efuse:w:0xff:m', 'lfuse:w:0x42:m', 'hfuse:w:0xd9:m', 'lock:w:0xff:m'])
		self.assertEqual(window.get_hexcode_fom_flash_buffer(), ':0100000001FE\n:00000001FF')

	def memories(self, command):
		"names of the memories in an avrdude command line"
		return [word.split(':')[0] for word in command.split() if ':' in word]

	def test_only_the_fuses_of_the_chip_are_used(self):
		for chip, expected in (('ATmega328P', ['efuse', 'lfuse', 'hfuse', 'lock']),
								('ATmega8', ['lfuse', 'hfuse', 'lock']),
								('ATtiny13', ['lfuse', 'hfuse', 'lock']),
								('ATtiny12', ['fuse', 'lock'])):
			window = self.chip_window(chip)
			for operation in (window.write_fuses_clicked, window.verify_fuses_clicked, 
								window.read_fuses_clicked):
				with self.subTest(chip = chip, operation = operation.__name__):
					self.wait_for_exit(window.terminal, operation, None)
					self.assertEqual(self.memories(calls()[-1]), expected)

	def test_changing_the_chip_forgets_the_previous_fuses(self):
		window = self.chip_window('ATtiny85')
		get = window.builder.get_object
		get('ef0').set_active(True)
		get('chip_combo').set_active_id('ATtiny12')
		# ATtiny12 has one fuse byte, shown in the low fuse column
		self.assertEqual(window.get_fuses_cmd(), ' -U fuse:w:0x52:m -U lock:w:0xff:m')
		self.assertEqual(get('lf7').get_label(), 'BODLEVEL')
		for name in ('ef0', 'hf0', 'efuse_entry', 'hfuse_entry'):
			self.assertFalse(get(name).get_sensitive(), name)
		self.assertEqual(get('efuse_entry').get_text(), '0xff')
		get('chip_combo').set_active_id('ATtiny85')
		self.assertTrue(get('ef0').get_sensitive())
		self.assertFalse(get('ef0').get_active())

	def test_read_fuses_shows_what_the_chip_has(self):
		window = self.chip_window()
		with mock.patch.object(window, 'run'):
			window.read_fuses_clicked(None)
		for memory, value in (('lfuse', '0xe2'), ('hfuse', '0xd1'), ('efuse', '0xfd'), ('lock', '0xcf')):
			with open('%s/%s.bin' % (window.work_dir, memory), 'w') as f:
				f.write(value + '\n')
		window.show_fuses(0)
		self.assertEqual(window.get_fuses_cmd().split()[1::2],
			['efuse:w:0xfd:m', 'lfuse:w:0xe2:m', 'hfuse:w:0xd1:m', 'lock:w:0xcf:m'])
		self.assertEqual(window.builder.get_object('lfuse_entry').get_text(), '0xe2')


if __name__ == '__main__':
	unittest.main()
