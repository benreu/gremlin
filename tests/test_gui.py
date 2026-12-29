"""The real windows on top of fake tools. Needs a display: use xvfb-run."""
import os
import unittest
from unittest import mock

import harness
from harness import GuiTestCase, calls, known_bug, pump_until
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

	@known_bug('B2')
	def test_quit_menu_item(self):
		self.gui.source_buffer.set_modified(False)
		with mock.patch.object(gremlin.Gtk, 'main_quit') as main_quit:
			self.gui.quit_activated(None)
		main_quit.assert_called_once()

	@known_bug('B6')
	def test_example_opens_in_a_new_window(self):
		with mock.patch.object(gremlin.subprocess, 'Popen') as popen:
			self.gui.open_gremlin_with_file(None, '/x.ino')
		with open(popen.call_args[0][0][0]) as f:
			self.assertTrue(f.readline().startswith('#!'))

	@known_bug('B9')
	def test_usbtinyisp_uses_the_arduino_cli_programmer_id(self):
		self.get('radiomenuitem1').set_active(True)
		self.assertEqual(self.gui.programmer, 'usbtinyisp')

	@known_bug('B10')
	def test_compile_without_a_board(self):
		self.gui.compile_clicked(None)

	@known_bug('B14')
	def test_open_file_with_one_word_comment_containing_a_colon(self):
		self.gui.filename = os.path.join(harness.SANDBOX, 'todo.gremlin')
		with open(self.gui.filename, 'w') as f:
			f.write('//TODO:\nvoid setup():\n\tx()\n')
		self.gui.load_code_from_file()

	@known_bug('B11')
	def test_serial_monitor_survives_a_split_character(self):
		self.gui.com_port = harness.FAKE_PORT
		self.gui.serial_monitor_button_clicked(None)
		monitor = self.gui.serial_instance
		self.addCleanup(monitor.window.destroy)
		monitor.ser.chunks = [b'20\xc2', b'\xb0C']
		text = lambda: monitor.serial_buffer.get_text(*monitor.serial_buffer.get_bounds(), True)
		pump_until(lambda: text() == '20°C', 500)
		self.assertEqual(text(), '20°C')


class ChipWindow(GuiTestCase):
	def test_factory_fuses_of_atmega328p(self):
		self.assertEqual(self.chip_window().get_fuses_cmd().split()[1::2],
			['efuse:w:0xff:m', 'lfuse:w:0x62:m', 'hfuse:w:0xd9:m', 'lock:w:0xff:m'])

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

	@known_bug('H2')
	def test_typed_fuse_value_is_the_one_written(self):
		window = self.chip_window()
		window.builder.get_object('lfuse_entry').set_text('0x42')
		self.assertIn('lfuse:w:0x42:m', window.get_fuses_cmd())

	@known_bug('H5')
	def test_no_efuse_for_a_chip_without_one(self):
		self.assertNotIn('efuse', self.chip_window('ATmega8').get_fuses_cmd())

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
							('part', 'sig', 'd lfuse', 'd hfuse', 'd efuse', 'quit')])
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


if __name__ == '__main__':
	unittest.main()
