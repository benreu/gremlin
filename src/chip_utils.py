# chip_utils.py
#
# Copyright (C) 2018 - reuben
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

from gi.repository import Gtk, GLib, Gdk, Vte
import xml.etree.ElementTree as xml
import configparser
import json
import os
import shlex
import shutil
import sys
import tempfile

UI_FILE = "src/chip_utils.ui"

# avrdude's names for the fuse bytes and the checkbuttons that show them.
# Chips with a single fuse byte use the checkbuttons of the low fuse
FUSE_WIDGETS = {'efuse': 'ef', 'lfuse': 'lf', 'hfuse': 'hf', 'fuse': 'lf'}
# prefix of the checkbuttons, entry with the same value as hex, number of bits
FUSE_ENTRIES = (('ef', 'efuse_entry', 8), ('lf', 'lfuse_entry', 8), 
				('hf', 'hfuse_entry', 8), ('lk', 'lk_fuse_entry', 6))

class GUI:
	file_name = None
	populating = False
	clock_combo_changed = False
	write_success_count = 0
	batch_running = False
	run_callback = None
	confirmed_question = None
	
	def __init__(self, main ):

		self.main = main
		
		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.builder.get_object('chip_completion').set_match_func(self.chip_matches)

		self.terminal = Vte.Terminal()
		self.terminal.set_scroll_on_output(True)
		self.terminal.connect('child-exited', self.run_finished)
		self.builder.get_object('scrolledwindow').add(self.terminal)
		self.window = self.builder.get_object('window1')
		self.window.show_all()
		
		self.BOD0 = None
		self.BOD1 = None
		self.BOD2 = None
		self.CKSEL0 = None
		self.CKSEL1 = None
		self.CKSEL2 = None
		self.CKSEL3 = None
		self.SUT0 = None
		self.SUT1 = None
		self.clock_is_changing = False
		self.chip_id = None
		self.fuse_bytes = []
		self.load_chips()


###########################  Clock to widgets config (unique per chip)


	def load_chips (self):
		chip_store = self.builder.get_object('chip_store')
		try:
			tree = xml.parse("AVR_fuses.xml")
			rootElement = tree.getroot()
			chips = rootElement.find('AVR_Fuses')
			for chip in chips.findall("AVR"):
				chip_store.append([chip.get('caption')])
		except Exception as e:
			self.show_message ('Error in xml fuse parsing: %s' % e)

	def chip_matches (self, completion, text, row):
		"whether to suggest this row, GTK passes the text in lower case"
		return text in self.builder.get_object('chip_store')[row][0].lower()

	def chip_match_selected (self, completion, model, row):
		self.builder.get_object('chip_combo').set_active_id(model[row][0])
		return True

	def chip_entry_activated (self, entry):
		self.select_typed_chip()

	def chip_entry_focus_changed (self, entry, is_focus):
		"this is not called when the user switches to another window"
		if entry.is_focus():
			return
		event = Gtk.get_current_event()
		clicked = event != None and event.type != Gdk.EventType.KEY_PRESS
		# later, because selecting a chip can open a dialog, but before redrawing
		# and before the mouse button is released
		GLib.idle_add(self.chip_entry_left, clicked, priority = GLib.PRIORITY_DEFAULT)

	def chip_entry_left (self, clicked):
		if not self.window.get_visible(): # it also loses the focus when closing
			return False
		# The click on a button is not finished yet. With another chip it would
		# write or save fuses that were not on the screen when it was clicked.
		# check_typed_chip() stops it instead.
		if not clicked or type(self.window.get_focus()) != Gtk.Button:
			self.select_typed_chip()
		return False

	def select_typed_chip (self):
		"""Select the chip that was typed. Part of the name is enough if no
		other chip has it, otherwise the text turns red."""
		entry = self.builder.get_object('chip_entry')
		text = entry.get_text().strip().lower()
		names = [row[0] for row in self.builder.get_object('chip_store')]
		if text == '':
			matches = [self.chip_id] if self.chip_id else []
		else:
			matches = [name for name in names if name.lower() == text] or\
						[name for name in names if text in name.lower()]
		if len(matches) == 1:
			self.builder.get_object('chip_combo').set_active_id(matches[0])
		elif text != '':
			entry.override_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(1,0,0,1))

	def check_typed_chip (self):
		"""Returns False if the box shows something else than the selected chip.
		Do not select it here, the user has to see the fuses of a chip first."""
		text = self.builder.get_object('chip_entry').get_text().strip()
		if text == (self.chip_id or ''):
			return True
		self.show_message("'%s' is not the selected chip. Press Enter in the box, "
							"or pick a chip from the list" % text)
		return False

	def chip_combo_changed (self, combo):
		"also called for every letter typed, then there is no active row"
		self.builder.get_object('chip_entry').override_color(Gtk.StateFlags.NORMAL, None)
		chip_id = combo.get_active_id()
		if chip_id in (None, self.chip_id): # keep the fuses
			return
		self.chip_id = chip_id
		self.reset_fusebits()
		self.populate_fusebit_labels()
		self.populate_clock_selections()
		self.populate_BOD_detection()
		self.load_main_cmd ()

	def reset_fusebits (self):
		"forget the previous chip, not every chip has the same fuse bytes"
		self.fuse_bytes = []
		self.BOD0 = self.BOD1 = self.BOD2 = None
		self.CKSEL0 = self.CKSEL1 = self.CKSEL2 = self.CKSEL3 = None
		self.SUT0 = self.SUT1 = None
		self.builder.get_object('bod_detection_label').set_label('')
		for prefix, entry, bits in FUSE_ENTRIES[:3]:
			self.builder.get_object(entry).set_sensitive(False)
			for bitnum in range(bits):
				cb = self.builder.get_object(prefix + str(bitnum))
				cb.set_label('bit %s' % bitnum)
				cb.set_tooltip_text(None)
				cb.set_active(False)
				cb.set_sensitive(False)

	def populate_fusebit_labels(self):
		try:
			tree = xml.parse("AVR_fuses.xml")
			rootElement = tree.getroot()
			chips = rootElement.find('AVR_Fuses')
			for chip in chips.findall("AVR"):
				if chip.get('caption') == self.chip_id:
					for fuse in chip.findall('Fuse'):
						fbyte = fuse.get('fuseByte')
						prefix = FUSE_WIDGETS[fbyte]
						if fbyte not in self.fuse_bytes:
							self.fuse_bytes.append(fbyte)
						cb = self.builder.get_object(prefix + fuse.get('bit'))
						cb.set_label(fuse.get('name'))
						cb.set_tooltip_text(fuse.get('desc'))
						cb.set_active(not int(fuse.get('default')))
						cb.set_sensitive(True)
					for prefix, entry, bits in FUSE_ENTRIES[:3]:
						used = self.builder.get_object(prefix + '0').get_sensitive()
						self.builder.get_object(entry).set_sensitive(used)
					break
			else:
				message = "Chip %s not found in xml file!" % self.chip_id 
				self.show_message (message)
		except Exception as e:
			self.show_message ('Error in xml fuse parsing: %s' % e)

	def populate_clock_selections (self):
		clock_store = self.builder.get_object('clock_store')
		clock_store.clear()
		try:
			tree = xml.parse("AVR_fuses.xml")
			rootElement = tree.getroot()
			chips = rootElement.find('AVR_Fuses')
			for chip in chips.findall("AVR"):
				if chip.get('caption') == self.chip_id:
					CKlist = chip.find('ClockSelection')
					widgets = CKlist.find('Widgets')
					self.CKSEL0 = self.builder.get_object(widgets.get("CKSEL0widget"))
					self.CKSEL1 = self.builder.get_object(widgets.get("CKSEL1widget"))
					self.CKSEL2 = self.builder.get_object(widgets.get("CKSEL2widget"))
					self.CKSEL3 = self.builder.get_object(widgets.get("CKSEL3widget"))
					self.SUT0 = self.builder.get_object(widgets.get("SUT0widget"))
					self.SUT1 = self.builder.get_object(widgets.get("SUT1widget"))
					for CK in CKlist.findall('Setting'):
						clock_store.append([CK.get("bin"), CK.get('caption')])
						active = not self.CKSEL0.get_active()
						if int(active) != int(CK.get('Fuse1')):
							continue
						active = not self.CKSEL1.get_active()
						if int(active) != int(CK.get('Fuse2')):
							continue
						active = not self.CKSEL2.get_active()
						if int(active) != int(CK.get('Fuse3')):
							continue
						active = not self.CKSEL3.get_active()
						if int(active) != int(CK.get('Fuse4')):
							continue
						active = not self.SUT0.get_active()
						if int(active) != int(CK.get('Fuse5')):
							continue
						active = not self.SUT1.get_active()
						if int(active) != int(CK.get('Fuse6')):
							continue
						self.builder.get_object("clock_combo").set_active_id(CK.get("bin"))
					break
		except Exception as e:
			self.show_message ('Error in xml clock parsing: %s' % e)

	def get_clock_setting (self):
		try:
			tree = xml.parse("AVR_fuses.xml")
			rootElement = tree.getroot()
			chips = rootElement.find('AVR_Fuses')
			for chip in chips.findall("AVR"):
				if chip.get('caption') == self.chip_id:
					CKlist = chip.find('ClockSelection')
					widgets = CKlist.find('Widgets')
					for CK in CKlist.findall('Setting'):
						active = not self.CKSEL0.get_active()
						if int(active) != int(CK.get('Fuse1')):
							continue
						active = not self.CKSEL1.get_active()
						if int(active) != int(CK.get('Fuse2')):
							continue
						active = not self.CKSEL2.get_active()
						if int(active) != int(CK.get('Fuse3')):
							continue
						active = not self.CKSEL3.get_active()
						if int(active) != int(CK.get('Fuse4')):
							continue
						active = not self.SUT0.get_active()
						if int(active) != int(CK.get('Fuse5')):
							continue
						active = not self.SUT1.get_active()
						if int(active) != int(CK.get('Fuse6')):
							continue
						self.builder.get_object("clock_combo").set_active_id(CK.get("bin"))
					break
		except Exception as e:
			self.show_message ('Error in xml clock parsing: %s' % e)

	def populate_BOD_detection (self):
		level_text = 'BOD setting not found!'
		try:
			tree = xml.parse("AVR_fuses.xml")
			rootElement = tree.getroot()
			fuses=rootElement.find('AVR_Fuses')
			for chip in fuses.findall("AVR"):
				if chip.get('caption') == self.chip_id:
					BODlist = chip.find('BrownOutDetection')
					widgets = BODlist.find('Widgets')
					self.BOD0 = self.builder.get_object(widgets.get("BOD0widget"))
					self.BOD1 = self.builder.get_object(widgets.get("BOD1widget"))
					self.BOD2 = self.builder.get_object(widgets.get("BOD2widget"))
					for BOD in BODlist.findall('Setting'):
						active = not self.BOD0.get_active()
						if int(active) != int(BOD.get('Fuse1')):
							continue
						active = not self.BOD1.get_active()
						if int(active) != int(BOD.get('Fuse2')):
							continue
						active = not self.BOD2.get_active()
						if int(active) != int(BOD.get('Fuse3')):
							continue
						level_text = BOD.get('caption')
						break
					break
			self.builder.get_object("bod_detection_label").set_label(level_text)
		except Exception as e:
			self.show_message ('Error in xml BOD parsing: %s' % e)

	def get_BOD_setting(self):
		level_text = 'BOD setting not found!'
		try:
			tree = xml.parse("AVR_fuses.xml")
			rootElement = tree.getroot()
			fuses=rootElement.find('AVR_Fuses')
			for chip in fuses.findall("AVR"):
				if chip.get('caption') == self.chip_id:
					BODlist = chip.find('BrownOutDetection')
					for BOD in BODlist.findall('Setting'):
						active = not self.BOD0.get_active()
						if int(active) != int(BOD.get('Fuse1')):
							continue
						active = not self.BOD1.get_active()
						if int(active) != int(BOD.get('Fuse2')):
							continue
						active = not self.BOD2.get_active()
						if int(active) != int(BOD.get('Fuse3')):
							continue
						level_text = BOD.get('caption')
						break
					break
			self.builder.get_object("bod_detection_label").set_label(level_text)
		except Exception as e:
			self.show_message ('Error in xml BOD parsing: %s' % e)

	def fusebits_clicked (self, widget):
		if widget in [self.BOD0, self.BOD1, self.BOD2]:
			self.get_BOD_setting()
		if widget in [self.CKSEL0, self.CKSEL1, self.CKSEL2, self.CKSEL3, self.SUT0, self.SUT1]:
			self.clock_is_changing = True
			self.get_clock_setting()
			self.clock_is_changing = False

	def chip_clock_combo_changed (self, combo):
		config = combo.get_active_id()
		if self.clock_is_changing == True or config == None:
			return
		self.CKSEL3.set_active(not bool(int(config[0])))
		self.CKSEL2.set_active(not bool(int(config[1])))
		self.CKSEL1.set_active(not bool(int(config[2])))
		self.CKSEL0.set_active(not bool(int(config[3])))
		self.SUT1.set_active(not bool(int(config[4])))
		self.SUT0.set_active(not bool(int(config[5])))

	def fuse_hex_checkbuttons_toggled (self, checkbutton):
		self.show_fuse_bytes()

	def fuse_entry_activated (self, entry):
		self.apply_fuse_entries()

	def apply_fuse_entries (self):
		"""Set the checkbuttons to the values typed in the entries. Returns 
		False if one is not valid. Call this before using the fuses."""
		values = []
		for prefix, entry_name, bits in FUSE_ENTRIES:
			entry = self.builder.get_object(entry_name)
			try:
				values.append((prefix, bits, self.parse_fuse_byte(entry.get_text())))
				entry.override_color(Gtk.StateFlags.NORMAL, None)
			except ValueError as e:
				entry.override_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(1,0,0,1))
				self.show_message(e)
				return False
		# only now, because changing a checkbutton updates all entries
		for prefix, bits, value in values:
			self.set_fuse_byte(prefix, bits, value)
		return True

	def parse_fuse_byte (self, text):
		value = int(text, 16)
		if not 0 <= value <= 255:
			raise ValueError("%s is not between 0x00 and 0xff" % text)
		return value

########################  Project load/save and chip read/write

	def load_main_cmd(self):
		self.main_cmd = "/usr/bin/avrdude -p %s %s %s" % 	(self.chip_id ,
														self.main.chip_utils_programmer, 
														self.main.protocol)

	def delete_event (self, window, event):
		if self in self.main.running_windows:
			return not self.main.confirm_stop(self.window)

	def destroy_window (self, window):
		self.main.chip_utils = None
		self.run_callback = None
		self.main.set_running(self, False)

	def save_to_file_clicked (self, button):
		if self.file_name == None:
			self.save_as_file ()
		else:
			self.save_to_file()

	def save_as_file_clicked (self, button):
		self.save_as_file ()
		
	def save_as_file (self):
		if not self.check_typed_chip():
			return
		dialog = self.builder.get_object('file_save_dialog')
		dialog.set_current_folder (self.main.folder_path)
		if self.file_name:
			dialog.set_filename(self.file_name)
		result = dialog.run()
		dialog.hide()
		if result != Gtk.ResponseType.ACCEPT:
			return
		self.file_name = dialog.get_filename()
		if not self.file_name.endswith(".gcp"):
			self.file_name += ".gcp"
		self.save_to_file()
		self.builder.get_object('filename_label').set_label(self.file_name)

	def load_from_file_clicked (self, button):
		dialog = self.builder.get_object('file_open_dialog')
		dialog.set_current_folder (self.main.folder_path)
		result = dialog.run()
		dialog.hide()
		if result != Gtk.ResponseType.ACCEPT:
			return
		self.file_name = dialog.get_filename()
		self.write_success_count = 0
		self.builder.get_object('write_success_count').set_label('0')
		config = configparser.ConfigParser()
		try:
			config.read(self.file_name)
		except Exception as e:
			self.show_message(e)
			return
		try:
			chip_id = config.get("DATA", "chip_id")
		except Exception as e:
			print(e)
			chip_id = 'None'
		if chip_id != 'None': # that was saved when no chip was selected
			if not self.builder.get_object('chip_combo').set_active_id(chip_id):
				self.show_message("Unknown chip '%s' in %s" % (chip_id, self.file_name))
				return
		if self.chip_id == None:
			self.show_message("No chip selected, and no chip data in file")
			return
		try:
			flash = config.get("DATA", "flash")
			eeprom = config.get("DATA", "eeprom")
			low_fuse = self.parse_fuse_byte(config.get("DATA", "low_fuse"))
			high_fuse = self.parse_fuse_byte(config.get("DATA", "high_fuse"))
			ext_fuse = self.parse_fuse_byte(config.get("DATA", "ext_fuse"))
			lock_fuse = self.parse_fuse_byte(config.get("DATA", "lock_fuse"))
		except Exception as e:
			self.show_message(e)
			return
		self.builder.get_object('flash_buffer').set_text(flash)
		self.builder.get_object('eeprom_buffer').set_text(eeprom)
		self.set_fuse_byte('lf', 8, low_fuse)
		self.set_fuse_byte('hf', 8, high_fuse)
		self.set_fuse_byte('ef', 8, ext_fuse)
		self.set_fuse_byte('lk', 6, lock_fuse)
		self.builder.get_object('filename_label').set_label(self.file_name)

	def get_hexcode_fom_flash_buffer (self):
		buf = self.builder.get_object('flash_buffer')
		start_iter = buf.get_start_iter()
		end_iter = buf.get_end_iter()
		return buf.get_text(start_iter, end_iter, True)

	def get_hexcode_fom_eeprom_buffer (self):
		buf = self.builder.get_object('eeprom_buffer')
		start_iter = buf.get_start_iter()
		end_iter = buf.get_end_iter()
		return buf.get_text(start_iter, end_iter, True)

	def save_to_file (self):
		if not self.check_typed_chip() or not self.apply_fuse_entries():
			return
		low_fuse = self.builder.get_object('lfuse_entry').get_text()
		high_fuse = self.builder.get_object('hfuse_entry').get_text()
		ext_fuse = self.builder.get_object('efuse_entry').get_text()
		lock_fuse = self.builder.get_object('lk_fuse_entry').get_text()
		flash = self.get_hexcode_fom_flash_buffer()
		eeprom = self.get_hexcode_fom_eeprom_buffer()
		config = configparser.ConfigParser()
		if not config.has_section('DATA'):
			config.add_section('DATA')
		config.set("DATA", "flash", flash)
		config.set("DATA", "eeprom", eeprom)
		config.set("DATA", "low_fuse", str(low_fuse))
		config.set("DATA", "high_fuse", str(high_fuse))
		config.set("DATA", "ext_fuse", str(ext_fuse))
		config.set("DATA", "lock_fuse", str(lock_fuse))
		config.set("DATA", "chip_id", str(self.chip_id))
		try:
			with open(self.file_name, 'w') as fp:
				config.write(fp)
		except Exception as e:
			self.show_message(e)

	def write_chip_project_clicked (self, button):
		if self.batch_running:
			# Ctrl+C, the script finishes the chip it is writing first
			self.terminal.feed_child(b'\x03')
			return
		if not self.prepare() or not self.apply_fuse_entries():
			return
		if not self.write_flash_to_temp_file ():
			return
		# many projects do not use the EEPROM, avrdude fails on an empty file
		has_eeprom = self.get_hexcode_fom_eeprom_buffer().strip() != ''
		batch = self.builder.get_object('batch_mode_button').get_active()
		if not self.confirm_write_chip (has_eeprom, batch):
			return
		if batch:
			# A batch reads the files again for every chip. In the usual folder
			# other chip windows overwrite them, and closing Gremlin deletes
			# them while the last chip is still being written.
			self.work_dir = tempfile.mkdtemp(prefix = 'gremlin-batch-')
			self.write_flash_to_temp_file ()
		cmd = ' -U flash:w:%s/flash.hex:a' % self.work_dir
		if has_eeprom:
			self.write_eeprom_to_temp_file ()
			cmd += ' -U eeprom:w:%s/eeprom.hex:a' % self.work_dir
		cmd += self.get_fuses_cmd ()
		if batch:
			self.start_batch(cmd)
		else:
			self.run(self.main_cmd + cmd, self.write_finished)

	def confirm_write_chip (self, has_eeprom, batch):
		"""Wrong fuses or lock bits can make a chip unusable. Ask only once
		for the same settings, to write many chips in a row. A batch always
		asks, because it also writes the chips that are put in later."""
		chips = self.chip_id
		if batch:
			chips = "every %s put in the socket" % self.chip_id
		if has_eeprom:
			question = "Write flash, EEPROM, fuses and lock bits to %s?\n" % chips
		else:
			question = "Write flash, fuses and lock bits to %s?\n"\
						"The EEPROM box is empty and will be skipped.\n" % chips
		if batch:
			question += "Each chip is erased first, including one that is in "\
						"the socket now.\n"
		for memory, prefix, bits in self.get_fuse_memories():
			question += "\n%s 0x%02x" % (memory, self.get_fuse_byte(prefix, bits))
		if batch:
			return self.ask(question, "Write batch")
		if question != self.confirmed_question:
			if not self.ask(question, "Write chip"):
				return False
			self.confirmed_question = question
		return True

	def batch_mode_toggled (self, button):
		self.show_mode()

	def show_mode (self):
		"set the buttons that depend on the batch mode"
		batch_mode_button = self.builder.get_object('batch_mode_button')
		batch_mode = batch_mode_button.get_active()
		label = '_Write (F3)'
		if self.batch_running:
			label = '_Stop batch (F3)'
		elif batch_mode:
			label = '_Write batch (F3)'
		self.builder.get_object('chip_write_button').set_label(label)
		self.builder.get_object('chip_read_button').set_sensitive(not batch_mode)
		batch_mode_button.set_sensitive(not self.batch_running)

	def start_batch (self, write_cmd):
		"""write every chip that is put in the socket. The script takes the
		same options as avrdude"""
		script = os.path.abspath('src/avr_batch.py')
		cmd = '%s %s --log %s/batch.log --avrdude %s%s' % (
								shlex.quote(sys.executable), shlex.quote(script),
								self.work_dir, self.main_cmd, write_cmd)
		self.batch_running = True
		self.show_mode()
		self.run(cmd, self.batch_finished)

	def batch_finished (self, status):
		self.batch_running = False
		self.show_mode()
		self.add_to_write_count(self.count_passed_chips())
		shutil.rmtree(self.work_dir)
		# -1: the script did not start, run_started() has shown the reason
		# 130: stopped by the user
		if status != -1 and os.waitstatus_to_exitcode(status) not in (0, 130):
			self.show_message ("Batch stopped! Check output.")

	def count_passed_chips (self):
		"successful writes in the log of the last batch"
		try:
			with open(self.work_dir + '/batch.log') as fp:
				events = [json.loads(line) for line in fp]
		except FileNotFoundError: # the script stopped before the first chip
			return 0
		return len([e for e in events if e['event'] == 'result' and e['ok']])

	def read_chip_project_clicked (self, button):
		if not self.prepare():
			return
		cmd = self.main_cmd + ' -U flash:r:%s/flash.hex:i' % self.work_dir
		self.run(cmd, lambda status: self.read_flash(status, True))

	def read_flash_clicked (self, button):
		if not self.prepare():
			return
		cmd = self.main_cmd + ' -U flash:r:%s/flash.hex:i' % self.work_dir
		self.run(cmd, self.read_flash)
		
	def read_flash (self, result, project = False):
		if result != 0:
			self.show_message ("Read failed! Check output in terminal.")
			return
		with open(self.work_dir+'/flash.hex','r') as fp:
			code = fp.read()
			self.builder.get_object('flash_buffer').set_text(code)
		if project == True:
			cmd = self.main_cmd + ' -U eeprom:r:%s/eeprom.hex:i' % self.work_dir
			self.run(cmd, lambda status: self.read_eeprom(status, True))

	def write_flash_to_temp_file (self):
		"write the flash in the GUI to work_dir/flash.hex, returns False if it is empty"
		code = self.get_hexcode_fom_flash_buffer ()
		if code.strip() == '':
			self.show_message("The flash box is empty")
			return False
		with open(self.work_dir + '/flash.hex', 'w') as fp: 
			fp.write(code)
		return True

	def write_flash_clicked (self, button):
		if not self.prepare():
			return
		if not self.write_flash_to_temp_file ():
			return
		cmd = '%s -U flash:w:%s/flash.hex:a' % (self.main_cmd, self.work_dir)
		self.run(cmd, self.write_finished)

	def verify_flash_clicked (self, button):
		if not self.prepare():
			return
		if not self.write_flash_to_temp_file ():
			return
		cmd = '%s -U flash:v:%s/flash.hex:a' % (self.main_cmd, self.work_dir)
		self.run(cmd, self.verify_finished)
		
	def verify_finished (self, result):
		if result != 0:
			self.show_message ("Verify failed! Check output.")
		else:
			self.show_success()

	def verify_eeprom_clicked (self, button):
		if not self.prepare():
			return
		if not self.write_eeprom_to_temp_file ():
			return
		cmd = '%s -U eeprom:v:%s/eeprom.hex:a' % (self.main_cmd, self.work_dir)
		self.run(cmd, self.verify_finished)

	def write_eeprom_to_temp_file (self):
		"write the eeprom in the GUI to work_dir/eeprom.hex, returns False if it is empty"
		code = self.get_hexcode_fom_eeprom_buffer()
		if code.strip() == '':
			self.show_message("The EEPROM box is empty")
			return False
		with open(self.work_dir + '/eeprom.hex', 'w') as fp: 
			fp.write(code)
		return True

	def write_eeprom_clicked (self, button):
		if not self.prepare():
			return
		if not self.write_eeprom_to_temp_file ():
			return
		cmd = '%s -U eeprom:w:%s/eeprom.hex:a' % (self.main_cmd, self.work_dir)
		self.run(cmd, self.write_finished)

	def read_eeprom_clicked (self, button):
		if not self.prepare():
			return
		cmd = self.main_cmd + ' -U eeprom:r:%s/eeprom.hex:i' % self.work_dir
		self.run(cmd, self.read_eeprom)
		
	def read_eeprom (self, result, project = False):
		if result != 0:
			self.show_message ("Read failed! Check output.")
			return
		with open(self.work_dir+'/eeprom.hex','r') as fp:
			code = fp.read()
			self.builder.get_object('eeprom_buffer').set_text(code)
		if project == True:
			self.read_fuses()

	def verify_fuses_clicked (self, button):
		if not self.prepare() or not self.apply_fuse_entries():
			return
		cmd = self.get_fuses_cmd('v')
		self.run(self.main_cmd + cmd, self.verify_finished)

	def read_fuses_clicked (self, button):
		if not self.prepare():
			return
		self.read_fuses()

	def read_fuses(self):
		cmd = self.main_cmd
		for memory, prefix, bits in self.get_fuse_memories():
			cmd += ' -U %s:r:%s/%s.bin:h' % (memory, self.work_dir, memory)
		self.run(cmd, self.show_fuses)
		
	def show_fuses (self, result):
		if result != 0:
			self.show_message ("Read failed! Check output.")
			return
		values = []
		for memory, prefix, bits in self.get_fuse_memories():
			with open('%s/%s.bin' % (self.work_dir, memory), 'r') as fp:
				values.append((prefix, bits, int(fp.readline(), 16)))
		for prefix, bits, value in values:
			self.set_fuse_byte(prefix, bits, value)

	def write_fuses_clicked (self, button):
		if not self.prepare() or not self.apply_fuse_entries():
			return
		cmd = self.main_cmd + self.get_fuses_cmd()
		self.run(cmd, self.write_finished)

	def get_fuse_memories (self):
		"""fuse bytes the selected chip has, and the lock byte, as a list of 
		(avrdude's name, prefix of the checkbuttons, number of bits)"""
		memories = [(name, prefix, 8) for name, prefix in FUSE_WIDGETS.items() 
												if name in self.fuse_bytes]
		return memories + [('lock', 'lk', 6)] # last, it can block the others

	def get_fuse_byte (self, prefix, bits):
		"unused bits are 1"
		value = 255
		for bn in range(bits):
			if self.builder.get_object(prefix + str(bn)).get_active():
				value -= 1 << bn
		return value

	def set_fuse_byte (self, prefix, bits, value):
		for bn in range(bits):
			cb = self.builder.get_object(prefix + str(bn))
			cb.set_active(not value & (1 << bn))
		self.show_fuse_bytes()

	def show_fuse_bytes (self):
		"write the state of the checkbuttons to the entries"
		for prefix, entry, bits in FUSE_ENTRIES:
			text = '0x%02x' % self.get_fuse_byte(prefix, bits)
			self.builder.get_object(entry).set_text(text)

	def get_fuses_cmd (self, operation = 'w'):
		"avrdude arguments to write (w) or verify (v) the fuses and lock bits"
		cmd = ''
		for memory, prefix, bits in self.get_fuse_memories():
			cmd += ' -U %s:%s:0x%02x:m' % (memory, operation, self.get_fuse_byte(prefix, bits))
		return cmd
		
	def write_finished (self, result):
		if result != 0:
			self.show_message ("Write failed! Check output.")
		else:
			self.add_to_write_count(1)
			self.show_success()

	def add_to_write_count (self, chips):
		self.write_success_count += chips
		self.builder.get_object('write_success_count').set_label(str(self.write_success_count))

	def write_success_count_clicked (self, button):
		self.write_success_count = 0
		button.set_label("0")

	def prepare (self):
		"""Call this first in every operation. It returns False when no
		operation can start, otherwise the terminal and work_dir are ready."""
		if not self.check_typed_chip():
			return False
		if self.chip_id == None:
			self.show_message("Select a chip first")
			return False
		if self in self.main.running_windows:
			self.show_message("Wait until avrdude has finished")
			return False
		self.main.check_work_dir()
		self.work_dir = self.main.work_dir
		self.load_main_cmd()
		self.terminal.reset(True, True)
		return True

	def show_success (self):
		dialog = Gtk.MessageDialog(self.window,
									0,
									Gtk.MessageType.INFO,
									Gtk.ButtonsType.CLOSE,
									"Success")
		GLib.timeout_add_seconds(1, dialog.destroy)
		dialog.run()

	def ask (self, message, button_label):
		"returns True when the button with button_label is clicked"
		dialog = Gtk.MessageDialog(self.window,
									0,
									Gtk.MessageType.QUESTION,
									Gtk.ButtonsType.NONE,
									message)
		dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
		dialog.add_button(button_label, Gtk.ResponseType.ACCEPT)
		response = dialog.run()
		dialog.destroy()
		return response == Gtk.ResponseType.ACCEPT

	def show_message (self, message):
		dialog = Gtk.MessageDialog(self.window,
									0,
									Gtk.MessageType.ERROR,
									Gtk.ButtonsType.CLOSE,
									str(message))
		dialog.run()
		dialog.destroy()

	def run (self, cmd, callback, keys = None):
		"""Run cmd in the terminal and call callback with its exit status,
		0 means success. keys are typed into the terminal."""
		if self.builder.get_object('verbose_checkbutton').get_active():
			print (cmd)
		self.terminal.spawn_async(
								Vte.PtyFlags.DEFAULT,
								self.work_dir,
								shlex.split(cmd),
								[],
								GLib.SpawnFlags.DEFAULT,
								None,
								None,
								-1,
								None,
								self.run_started,
								keys
								)
		self.run_callback = callback
		self.main.set_running(self, True)

	def run_started (self, terminal, pid, error, keys):
		if error != None:
			self.show_message(error.message)
			self.run_finished(terminal, -1)
		elif keys != None:
			terminal.feed_child(keys)

	def run_finished (self, terminal, status):
		callback, self.run_callback = self.run_callback, None
		if callback == None:
			return
		self.main.set_running(self, False)
		callback(status)

	def erase_chip_clicked (self, button):
		if not self.prepare():
			return
		if self.ask("Chip erase!\nAre you sure?", "Erase chip"):
			self.run(self.main_cmd + " -e", self.erase_finished)

	def erase_finished (self, result):
		if result != 0:
			self.show_message ("Erase failed! Check output.")
		else:
			self.show_success()

	def info_clicked (self, button):
		if not self.prepare():
			return
		keys = 'part\nsig\n'
		for fuse_byte in self.fuse_bytes:
			keys += 'd %s\n' % fuse_byte
		keys += 'quit\n'
		self.run(self.main_cmd + ' -t', self.info_finished, keys.encode())

	def info_finished (self, result):
		if result != 0:
			self.show_message ("Reading chip info failed! Check output.")
