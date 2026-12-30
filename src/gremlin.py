# gremlin.py
# Copyright (C) 2016 reuben
# 
# gremlin is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
# 
# gremlin is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License for more details.
# 
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('GtkSource', '3.0')
gi.require_version('Vte', '2.91')
from gi.repository import Gtk, Gio, Gdk, GtkSource, GObject, GLib, Vte
import os, re, sys, subprocess, glob, shutil, tempfile, threading
from multiprocessing import Queue, Process
from queue import Empty
from subprocess import Popen, PIPE, STDOUT
import serial
import parser, chip_utils, preferences, terminal, typed_combo

UI_FILE = "src/gremlin.ui"

def find_sketches (folder):
	"""Sorted list of the sketches in folder as (name, path), and of the folders
	that contain sketches as (name, list like this one)"""
	try:
		entries = sorted(os.scandir(folder), key = lambda entry: entry.name.lower())
	except OSError: # no permission, or it does not exist
		return []
	sketches = []
	for entry in entries:
		if entry.name.startswith('.'):
			continue
		if entry.is_dir(follow_symlinks = False):
			content = find_sketches(entry.path)
			if len(content) > 0:
				sketches.append((entry.name, content))
		elif entry.name.endswith('.gremlin'):
			sketches.append((entry.name[:-len('.gremlin')], entry.path))
		elif entry.name.endswith('.ino'):
			sketches.append((entry.name, entry.path))
	return sketches

class GUI:
	work_dir = None
	terminal = None
	com_port = None
	serial_instance = None
	uploading = False
	is_example = False	# Save asks for a name, to keep the original
	run_callback = None
	board_tag = None
	path = None
	
	def __init__(self):

		self.running_windows = set()
		self.builder = Gtk.Builder()
		GObject.type_register(GtkSource.View)
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)

		language_manager = GtkSource.LanguageManager()
		self.source_view = self.builder.get_object('gtksourceview1')
		self.source_buffer = GtkSource.Buffer()
		self.source_buffer.connect_after('changed', self.code_buffer_changed)
		self.source_view.set_buffer(self.source_buffer)
		self.source_buffer.set_language(language_manager.get_language('arduino'))
		completion = self.source_view.get_completion()
		keyword_provider = GtkSource.CompletionWords.new('Keywords')
		keyword_provider.register(self.source_buffer)
		completion.add_provider(keyword_provider) 

		self.search_context = GtkSource.SearchContext.new(self.source_buffer, None)
		self.search_settings = self.search_context.get_settings()
		self.search_settings.set_wrap_around (True)

		self.board_box = typed_combo.TypedCombo(self.builder.get_object('arduino_combo'))
		self.window = self.builder.get_object('window')
		self.statusbar = self.builder.get_object('statusbar1')
		self.search_grid = self.builder.get_object('grid1')
		
		self.make_shrinkable(self.builder.get_object('recentchooser1'))
		self.terminal = terminal.Terminal()
		self.terminal.connect('child-exited', self.run_finished)
		self.builder.get_object('scrolledwindow2').add(self.terminal)
		self.window.show_all()
		self.source_view.grab_focus()
		self.load_preferences()
		self.populate_ports()
		
		self.passed_filename_check()
		self.load_code_from_file()
		
		sort = Gtk.SortType.ASCENDING
		self.builder.get_object('function_store').set_sort_column_id(1, sort)
		self.builder.get_object('radiomenuitem2').set_active(True)

		self.check_work_dir()

	def make_shrinkable (self, widget):
		"the list of recent files is 264 pixels high or more, the terminal needs that"
		if isinstance(widget, Gtk.ScrolledWindow):
			widget.set_min_content_height(60)
		elif isinstance(widget, Gtk.Container):
			widget.forall(self.make_shrinkable)

	def find_entry_activated (self, entry):
		self.search_forward()

	def find_entry_search_changed (self, search_entry):
		search_text = search_entry.get_text()
		self.search_settings.set_search_text(search_text)
		# stay at the selected match as long as it fits
		self.search_forward (self.get_selection()[0])

	def cut_activated (self, menuitem):
		self.edit_focused_widget('cut-clipboard')

	def copy_activated (self, menuitem):
		if self.terminal.has_focus():
			self.terminal.copy_clipboard_format(Vte.Format.TEXT)
		else:
			self.edit_focused_widget('copy-clipboard')

	def paste_activated (self, menuitem):
		self.edit_focused_widget('paste-clipboard')

	def delete_activated (self, menuitem):
		self.edit_focused_widget('delete-from-cursor', Gtk.DeleteType.CHARS, 1)

	def edit_focused_widget (self, signal, *args):
		"send a keyboard signal to the focused entry, otherwise to the code"
		widget = self.window.get_focus()
		if not isinstance(widget, Gtk.Entry):
			widget = self.source_view
		widget.emit(signal, *args)

	def find_menuitem_activated (self, menuitem):
		self.search_grid.set_visible(True)
		self.builder.get_object('searchentry2').set_visible(False)
		self.builder.get_object('button15').set_visible(False)
		self.builder.get_object('button16').set_visible(False)
		result = self.source_buffer.get_selection_bounds()
		search_entry = self.builder.get_object('searchentry1')
		if len(result) == 2:
			start_iter, end_iter = result[0], result[1]
			search_text = self.source_buffer.get_text(start_iter, end_iter, True)
			# next line will trigger find_entry_search_changed 
			search_entry.set_text(search_text)
		search_entry.grab_focus()

	def find_and_replace_menuitem_activated (self, menuitem):
		result = self.source_buffer.get_selection_bounds()
		search_entry = self.builder.get_object('searchentry1')
		if len(result) == 2:
			start_iter, end_iter = result[0], result[1]
			search_text = self.source_buffer.get_text(start_iter, end_iter, True)
			# next line will trigger find_entry_search_changed 
			search_entry.set_text(search_text)
		self.search_grid.set_visible(True)
		self.builder.get_object('searchentry2').set_visible(True)
		self.builder.get_object('button15').set_visible(True)
		self.builder.get_object('button16').set_visible(True)

	def find_forward_button_clicked (self, button):
		self.search_forward ()

	def get_selection (self):
		"start and end of the selected text, or the cursor twice"
		cursor = self._get_iter_cursor(self.source_buffer)
		return self.source_buffer.get_selection_bounds() or (cursor, cursor)

	def search_forward (self, search_iter = None):
		"select the first match after the selected text, or after search_iter"
		result = self.search_context.forward(search_iter or self.get_selection()[1])
		valid, start_iter, end_iter = result[0], result[1], result[2]
		if valid == True:
			self.source_buffer.select_range(start_iter, end_iter)
			self.source_view.scroll_to_iter(end_iter, 0.1, True, 0.0, 0.5)

	def find_backward_button_clicked (self, button):
		result = self.search_context.backward(self.get_selection()[0])
		valid, start_iter, end_iter = result[0], result[1], result[2]
		if valid == True: 
			self.source_buffer.select_range(start_iter, end_iter)
			self.source_view.scroll_to_iter(start_iter, 0.1, True, 0.0, 0.5)

	def find_replace_button_clicked (self, button):
		result = self.source_buffer.get_selection_bounds()
		if len(result) == 2 :
			start_iter, end_iter = result[0], result[1]
			replace = self.builder.get_object('searchentry2').get_text()
			# this does nothing if another text is selected. Otherwise the
			# cursor is behind the new text, where the search goes on
			self.search_context.replace(start_iter, end_iter, replace, -1)
			self.search_forward()

	def find_replace_all_button_clicked (self, button):
		replace = self.builder.get_object('searchentry2').get_text()
		count = self.search_context.replace_all(replace, -1)
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Replaced: %s' % count)

	def line_number_entry_activated (self, entry, icon = None, event = None):
		line = entry.get_text().strip()
		self.statusbar.pop(2) # not 1, to show the previous message again
		if line == '':
			return
		try:
			line_number = int(line) - 1
		except ValueError:
			self.statusbar.push(2, 'Not a line number')
			return
		last_line = self.source_buffer.get_line_count() - 1
		line_number = max(0, min(line_number, last_line))
		text_iter = self.source_buffer.get_iter_at_line (line_number)
		self.source_buffer.place_cursor(text_iter)
		self.source_view.scroll_to_iter(text_iter, 0.1, True, 0.0, 0.5)

	def find_close_button_clicked (self, button):
		self.search_grid.set_visible(False)

	def preferences_activated (self, menuitem):
		# the new settings can change the board, see set_running()
		if self.running_windows:
			self.show_message('Wait until the current operation has finished')
			return
		preferences.PreferencesGUI(self)

	def load_preferences (self):
		previous_path = self.path
		self.path, self.folder_path = preferences.load()
		self.exe = "%s/arduino-cli" % self.path
		path_string = "Arduino folder is %s" % self.path
		self.builder.get_object('toolpath_directory_label').set_label(path_string)
		self.populate_sketch_menus()
		if self.path != previous_path:
			self.populate_boards()

	def serial_monitor_button_clicked (self, button):
		if not self.com_port:
			self.statusbar.pop(1)
			self.statusbar.push(1, 'No serial port selected!')
			self.populate_ports ()
			menu = self.builder.get_object('menu4')
			menu.popup_at_pointer()
			return
		if not self.serial_instance:
			if self.uploading: # opening the port would reset the Arduino
				self.is_busy()
				return
			import serial_window
			try:
				self.serial_instance = serial_window.SerialWindowGUI(self)
			except serial.SerialException as e:
				self.show_message(e)
		else:
			self.serial_instance.present()

	def populate_boards (self):
		selected_board = self.board_tag
		store = self.builder.get_object("arduino_store")
		store.clear()
		self.board_box.clear()
		self.board_tag = None
		try:
			output = subprocess.check_output([self.exe, "board", "listall"])
		except (OSError, subprocess.CalledProcessError) as e:
			self.show_message("The list of boards could not be loaded:\n%s\n\n"
							"Select the folder that contains arduino-cli in "
							"Edit > Preferences." % e)
			return
		for board in output.decode('utf8').split("\n"):
			board = board.split("  ")
			board = list(filter(None, board))
			if len(board) < 2:
				continue
			name = board[0]
			if name == "Board Name":
				continue
			identifier = board[1].strip(' ')
			if identifier.startswith("arduino"):
				row = store.append([name, identifier])
				if identifier == selected_board:
					self.builder.get_object('arduino_combo').set_active_iter(row)
	
	def serial_port_exists (self, port):
		"most /dev/ttyS* are only placeholders, the kernel calls those type 0"
		try:
			with open('/sys/class/tty/%s/type' % os.path.basename(port)) as f:
				return f.read().strip() != '0'
		except OSError:
			return True

	def populate_ports (self): 
		"never open the ports here, that resets the boards connected to them"
		menu = self.builder.get_object('menu4')
		for i in menu.get_children():
				menu.remove(i)
		tryports = glob.glob('/dev/ttyS*') + \
					glob.glob('/dev/ttyUSB*') + \
					glob.glob('/dev/ttyACM*')
		menu_item = Gtk.MenuItem.new_with_label("Select port")
		menu_item.set_sensitive(False)
		menu_item.show()
		menu.append(menu_item)
		for port in tryports:
			if port.startswith('/dev/ttyS') and not self.serial_port_exists(port):
				continue
			menu_item = Gtk.MenuItem.new_with_label(label = port)
			menu_item.connect('activate', 
							self.serial_port_menuitem_activated, 
							port)
			menu_item.show()
			menu.append(menu_item)

	def alphabetical_radiobutton_toggled (self, radiobutton):
		if radiobutton.get_active():
			self.builder.get_object('treeviewcolumn1').set_sort_column_id (0)
			self.builder.get_object('function_store').set_sort_column_id(0, 
														Gtk.SortType.ASCENDING)

	def line_number_radiobutton_toggled (self, radiobutton):
		if radiobutton.get_active():
			self.builder.get_object('treeviewcolumn1').set_sort_column_id (1)
			self.builder.get_object('function_store').set_sort_column_id(1, 
														Gtk.SortType.ASCENDING)

	def serial_port_menuitem_activated(self, menuitem, port):
		self.com_port = port
		if self.serial_instance:
			self.serial_instance.destroy()
		self.builder.get_object('label9').set_label(port)

	def passed_filename_check(self):
		try:
			self.filename = sys.argv[1]
		except:
			self.filename = "./untitled.gremlin"

	def compile_clicked (self, button):
		if self.is_busy() or not self.board_is_selected():
			return
		self.compile_code()

	def upload_clicked (self, button):
		if self.is_busy() or not self.board_is_selected():
			return
		if not self.com_port:
			self.statusbar.pop(1)
			self.statusbar.push(1, 'No serial port selected!')
			self.populate_ports ()
			menu = self.builder.get_object('menu4')
			menu.popup_at_pointer()
			return
		if self.code_compiled == False:
			self.compile_code(upload = True)
		else:
			self.terminal.reset(True, True)
			self.upload ()

	def view_parsed_code_activated (self, button):
		if self.builder.get_object('radiobutton1').get_active() == True:
			self.statusbar.pop(1)
			self.statusbar.push(1, 'Arduino code is not parsed, only Gremlin code')
			return
		file_location = "%s/sketch/sketch.ino" % self.work_dir
		result = parser.create_arduino_file (self.source_buffer, file_location)
		if result != True:
			self.show_message (result)
			return
		parser.view_code(file_location)
		
	def arduino_match_selected (self, completion, model, row):
		return self.board_box.match_selected(model, row)

	def arduino_entry_activated (self, entry):
		self.board_box.select_typed()

	def arduino_entry_focus_changed (self, entry, is_focus):
		self.board_box.focus_changed()

	def arduino_combo_changed(self, combo):
		if not self.board_box.changed():
			return
		if self.work_dir and os.path.exists(self.work_dir):
			shutil.rmtree(self.work_dir)
		self.work_dir = None
		self.check_work_dir()
		self.code_compiled = False
		self.chip_name = self.board_box.selected_name
		self.board_tag = self.board_box.selected_id
		self.chip_tag = '-p' + self.chip_name

	def ispmkii_toggled (self, checkmenuitem):
		if checkmenuitem.get_active() == True:
			self.builder.get_object('menuitem14').set_label('Programmer (AVRISP mkII)')
			self.programmer = "avrispmkii"
			self.chip_utils_programmer = "-cstk500v2"
			self.protocol = "-Pusb"

	def usbtinyisp_toggled (self, checkmenuitem):
		if checkmenuitem.get_active() == True:
			self.builder.get_object('menuitem14').set_label('Programmer (USBtinyISP)')
			self.programmer = "usbtinyisp"
			self.chip_utils_programmer = "-cusbtiny"
			self.protocol = ""

	def chip_utils_activated (self, menuitem = None):
		chip_utils.GUI(self)

	def port_menu_button_clicked (self, menubutton):
		if menubutton.get_active():
			self.populate_ports()

	def export_compiled_hex_activated (self, menuitem):
		from pathlib import Path
		p = Path(self.work_dir)
		for i in p.glob("sketch/build/**/*.ino.hex"):
			hex_file = i
			file_save_as = Gtk.FileChooserDialog("Save hex file",
												self.window,
												Gtk.FileChooserAction.SAVE,
												(Gtk.STOCK_CANCEL, 
												Gtk.ResponseType.CANCEL,
												Gtk.STOCK_SAVE, 
												Gtk.ResponseType.ACCEPT))
			file_save_as.set_current_folder(self.folder_path)
			file_save_as.set_current_name("untitled.hex")
			result = file_save_as.run()
			if result == Gtk.ResponseType.ACCEPT:
				filename = file_save_as.get_filename()
				with open(filename, 'wb') as f:
					f.write(hex_file.read_bytes())
			file_save_as.hide()
			break
		else:
			self.show_message ("*.ino.hex not found in the folder: \n %s/sketch/build" % self.work_dir)

	def run (self, arguments, callback):
		"""Run arduino-cli in the terminal and call callback with its exit
		status, 0 means success. Check is_busy() first."""
		self.terminal.spawn_async(
								Vte.PtyFlags.DEFAULT,
								self.work_dir,
								[self.exe] + arguments,
								[],
								GLib.SpawnFlags.DEFAULT,
								None,
								None,
								-1,
								None,
								self.run_started
								)
		self.run_callback = callback
		self.set_running(self, True)

	def run_started (self, terminal, pid, error):
		if error != None:
			self.show_message(error.message)
			self.run_finished(terminal, -1)

	def run_finished (self, terminal, status):
		callback, self.run_callback = self.run_callback, None
		if callback == None:
			return
		self.set_running(self, False)
		callback(status)

	def set_running (self, window, running):
		"keep track of the windows that have a program running"
		if running:
			self.running_windows.add(window)
		else:
			self.running_windows.discard(window)
		# choosing another board deletes the folder the program works in
		self.builder.get_object('arduino_combo').set_sensitive(not self.running_windows)

	def confirm_stop (self, window):
		"ask before closing window, which stops the programs running in it"
		dialog = Gtk.MessageDialog(window,
									0,
									Gtk.MessageType.WARNING,
									Gtk.ButtonsType.NONE,
									"A program is still running.\n"
									"Closing the window stops it. A chip that is "
									"being written can become unusable.")
		dialog.add_button("Keep waiting", Gtk.ResponseType.CANCEL)
		dialog.add_button("Close anyway", Gtk.ResponseType.ACCEPT)
		dialog.set_default_response(Gtk.ResponseType.CANCEL)
		response = dialog.run()
		dialog.destroy()
		return response == Gtk.ResponseType.ACCEPT

	def board_is_selected (self):
		if not self.board_box.is_settled():
			self.statusbar.pop(1)
			self.statusbar.push(1, "Press Enter to select the board '%s'" % self.board_box.get_text())
			self.board_box.entry.grab_focus_without_selecting()
			return False
		if self.board_tag:
			return True
		self.statusbar.pop(1)
		self.statusbar.push(1, 'No board selected!')
		self.builder.get_object('arduino_combo').popup()
		return False

	def is_busy (self):
		"only one program at a time can use the terminal"
		if self not in self.running_windows:
			return False
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Wait until the current operation has finished')
		return True

	def burn_bootloader_activated (self, menuitem):
		if self.is_busy() or not self.board_is_selected():
			return
		self.run(["burn-bootloader", "-b", self.board_tag, "-P", self.programmer], self.show_result)
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Burning Bootloader ...')

	def upload_using_programmer_activated (self, menuitem):
		if self.is_busy() or not self.board_is_selected():
			return
		if self.code_compiled == False:
			self.compile_code(upload_using_programmer = True)
		else:
			self.terminal.reset(True, True)
			self.upload_using_programmer ()

	def upload_using_programmer (self):
		self.run(["upload", "-v", "-b", self.board_tag, "-P", self.programmer, "./sketch/sketch.ino"], self.show_result)
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Upload Using Programmer ...')

	def upload (self):
		self.uploading = True
		if self.serial_instance:
			self.serial_instance.halt_serial_monitor ()
		self.run(["upload", "-v", "-b", self.board_tag, "-p", self.com_port, "./sketch/sketch.ino"], self.upload_callback)
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Uploading ...')
	
	def compile_code(self, upload = False, upload_using_programmer = False):
		if self.builder.get_object('checkbutton1').get_active () == False:
			self.file_save ()
		file_location = "%s/sketch/sketch.ino" % self.work_dir
		if self.builder.get_object('radiobutton1').get_active() == True:
			#compile native C
			start = self.source_buffer.get_start_iter()
			end = self.source_buffer.get_end_iter()
			text = self.source_buffer.get_text(start, end, True)
			f = open(file_location, 'w')
			f.write (text)
			f.close ()
		else:
			result = parser.create_arduino_file (self.source_buffer, 
															file_location)
			if result != True:
				self.show_message (result)
				return
		self.terminal.reset(True, True)
		self.run(["compile", "-b", self.board_tag, "-e", "./sketch/sketch.ino"], 
				lambda status: self.compile_callback(status, upload, upload_using_programmer))
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Compiling ...')
		# editing the code sets this to False again, also during the compile
		self.code_compiled = True

	def compile_callback (self, status, upload, upload_using_programmer):
		self.statusbar.pop(1)
		if status != 0:
			self.code_compiled = False
			self.statusbar.push(1, 'Compile failed!')
			return
		self.statusbar.push(1, 'Compiled')
		if upload == True:
			self.upload ()
		elif upload_using_programmer == True:
			self.upload_using_programmer ()

	def show_result (self, status):
		self.statusbar.pop(1)
		if status != 0:
			self.statusbar.push(1, 'Failed!')
		else:
			self.statusbar.push(1, 'Successful')

	def upload_callback(self, status):
		self.uploading = False
		self.show_result(status)
		if self.serial_instance:
			self.serial_instance.reopen_port ()

	def new_activated (self, menuitem):
		subprocess.Popen("./src/main.py")

	def file_open (self, menuitem):
		file_open = self.builder.get_object('filechooserdialog1')	#File > Open
		file_open.set_current_folder(self.folder_path)
		if self.filename != "./untitled.gremlin" and os.path.exists(self.filename):
			file_open.select_filename(self.filename)
		result = file_open.run()
		if result == Gtk.ResponseType.ACCEPT:
			file_ = file_open.get_filename()
			subprocess.Popen(["./src/main.py", file_])
		file_open.hide()


	def load_code_from_file (self):
		if self.filename.endswith('.gremlin') == True:
			self.builder.get_object('radiobutton2').set_active(True)
		else:
			self.builder.get_object('radiobutton1').set_active(True)
		try:
			with open(self.filename,"r") as f:
				code = f.read()
			if '\0' in code: # GTK would drop the rest of the text without an error
				raise ValueError("%s is not UTF-8 text" % self.filename)
		except Exception as e:
			self.show_message (e)
			# this window is empty, saving or compiling must not overwrite the file
			self.filename = "./untitled.gremlin"
			return
		examples = os.path.realpath(os.path.join(self.path, 'examples'))
		self.is_example = os.path.realpath(self.filename).startswith(examples + '/')
		self.source_buffer.begin_not_undoable_action()
		self.source_buffer.set_text(code)
		self.source_buffer.end_not_undoable_action()
		self.source_buffer.set_modified(False)
		self.populate_function_store ()
		final_name = (self.filename.split('/'))[-1:][0]
		self.window.set_title( "%s Gremlin" % final_name)

	def file_save (self, menuitem = None):					#File > Save
		if self.filename == ("./untitled.gremlin") or self.is_example:
			self.file_save_as ()
		else:
			self.save_to_file()

	def check_work_dir(self):
		if self.work_dir:
			return
		self.work_dir = tempfile.mkdtemp(prefix = 'gremlin-')
		os.mkdir("%s/sketch" % self.work_dir)							#sketch.ino needs to be in folder of the same name
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Init ...')
		
	def file_save_as (self, menuitem = None):
		file_save_as = self.builder.get_object('filechooserdialog2')	#File > Save As
		file_save_as.set_current_folder(self.folder_path)
		if self.is_example:
			file_save_as.set_current_name(os.path.basename(self.filename))
		elif self.filename != "./untitled.gremlin" and os.path.exists(self.filename):
			file_save_as.select_filename(self.filename)
		file_save_as.set_keep_above(True)
		result = file_save_as.run()
		if result == Gtk.ResponseType.ACCEPT:
			self.filename = file_save_as.get_filename()
			self.is_example = False
			self.save_to_file()
		file_save_as.hide()

	def save_to_file(self):
		code = self.source_buffer.get_text(self.source_buffer.get_start_iter(), 
											self.source_buffer.get_end_iter(),
											True)  #True is for hidden characters
		try:
			with open(self.filename,"w") as f:
				f.write(code)
		except Exception as e:
			self.show_message(e)
			return
		final_name = (self.filename.split('/'))[-1:][0]
		self.window.set_title( "%s Gremlin" % final_name) #should be OK to do this in "Save As" but ...
		self.statusbar.pop(1)
		self.statusbar.push(1, 'Done saving')
		self.source_buffer.set_modified(False)
		self.populate_function_store ()

	def code_buffer_changed (self, buffer_):
		self.code_compiled = False
		final_name = (self.filename.split('/'))[-1:][0]
		if self.source_buffer.get_modified():
			self.window.set_title( "*%s Gremlin" % final_name)
		else:
			self.window.set_title( "%s Gremlin" % final_name)

	def on_key_press(self, view, event):
		"""Check if the key press is 'Return' or 'Backspace' and indent or
		un-indent accordingly. """
		key_name = Gdk.keyval_name(event.keyval)
		if key_name not in ('Return', 'Backspace') or \
			len(self.source_buffer.get_selection_bounds()) != 0:
			# If some text is selected we want the default behavior of Return
			# and Backspace so we do nothing
			return
		if view.get_insert_spaces_instead_of_tabs():
			self.indent = ' ' * view.props.tab_width
		else:
			self.indent = '\t'
		if key_name == 'Return':
			line = self._get_current_line(self.source_buffer)
			old_indent = line[:len(line) - len(line.lstrip())]
			if line.endswith(':'):
				self.source_buffer.insert_at_cursor('\n' + old_indent + self.indent)
				return True
			elif re.match(r'(return|break|continue|pass)\b', line.lstrip()):
				# the end of a block, unless it is not indented or with something else
				new_indent = old_indent.removesuffix(self.indent)
				self.source_buffer.insert_at_cursor('\n' + new_indent)
				self._scroll_to_cursor(self.source_buffer, view)
				return True
		if key_name == 'BackSpace':
			line = self._get_current_line(self.source_buffer)
			if line.strip() == '' and line != '':
				length = len(self.indent)
				nb_to_delete = len(line) % length or length
				self._delete_before_cursor(self.source_buffer, nb_to_delete)
				self._scroll_to_cursor(self.source_buffer, view)
				return True

	def _get_current_line(self, buffer):
		iter_cursor = self._get_iter_cursor(buffer)
		iter_line = buffer.get_iter_at_line(iter_cursor.get_line())
		return buffer.get_text(iter_line, iter_cursor, False)

	def _get_current_line_nb(self, buffer):
		iter_cursor = self._get_iter_cursor(buffer)
		return iter_cursor.get_line()

	def _get_iter_cursor(self, buffer):
		cursor_position = buffer.get_property('cursor-position')
		return buffer.get_iter_at_offset(cursor_position)

	def _scroll_to_cursor(self, buffer, view):
		lineno = self._get_current_line_nb(buffer) + 1
		insert = buffer.get_insert()
		view.scroll_mark_onscreen(insert)

	def populate_function_store (self):
		store = self.builder.get_object('function_store')
		store.clear()
		start_iter = self.source_buffer.get_start_iter()
		end_iter = self.source_buffer.get_end_iter()
		text = self.source_buffer.get_text(start_iter, end_iter, True)
		for name, index in parser.find_functions(text):
			store.append([name, index])

	def function_row_activated (self, treeview, path, treeview_column):
		store = treeview.get_model()
		function_row = store[path][1]
		text_iter = self.source_buffer.get_iter_at_line (function_row)
		self.source_buffer.place_cursor(text_iter)
		self.source_view.scroll_to_iter(text_iter, 0.1, True, 0.0, 0.5)

	def view_log_activated (self, menuitem):
		import view_log
		view_log.ViewLogGUI()

	def quit_activated (self, menuitem):
		self.delete_event(self.window)

	def recent_chooser_activated (self, recent_chooser):
		uri = recent_chooser.get_current_uri()
		try:
			file_ = GLib.filename_from_uri(uri)[0]
		except GLib.Error:
			self.show_message("Cannot open %s" % uri)
			return
		subprocess.Popen(["./src/main.py", file_])

	def functions_toggled (self, check_menuitem):
		function_widget = self.builder.get_object('box6')
		visible = check_menuitem.get_active()
		function_widget.set_visible (visible)

	def delete_event (self, window, event = None):
		# this also stops the programs of the chip utils windows
		if self.running_windows and not self.confirm_stop(self.window):
			return True
		if self.source_buffer.get_modified():
			unsaved_dialog = self.builder.get_object('unsaved_dialog')
			response = unsaved_dialog.run()
			unsaved_dialog.hide()
			if response == Gtk.ResponseType.ACCEPT:
				self.file_save()
				if self.source_buffer.get_modified(): # save operation may have failed
					return True
			elif response == Gtk.ResponseType.CANCEL:
				return True #block closing the main window
		if self.work_dir and os.path.exists(self.work_dir):
			shutil.rmtree(self.work_dir)
		Gtk.main_quit()

	def populate_sketch_menus (self):
		"fill the Sketches and Examples menus"
		for menu_name, folder in (('menu5', self.folder_path), 
									('menu6', os.path.join(self.path, 'examples'))):
			menu = self.builder.get_object(menu_name)
			# do not wait for this, the folder can be somebody's whole home
			threading.Thread(target = self.scan_sketches, args = (menu, folder), 
								daemon = True).start()

	def scan_sketches (self, menu, folder):
		"runs in a thread, only the main thread may use GTK"
		GLib.idle_add(self.show_sketches, menu, folder, find_sketches(folder))

	def show_sketches (self, menu, folder, sketches):
		for menuitem in menu.get_children():
			menu.remove(menuitem)
		self.add_sketches_to_menu(menu, sketches)
		if len(sketches) == 0:
			menuitem = Gtk.MenuItem(label = 'No sketches in %s' % folder)
			menuitem.set_sensitive(False)
			menu.add(menuitem)
		menu.show_all()

	def add_sketches_to_menu (self, menu, sketches):
		for name, content in sketches:
			menuitem = Gtk.MenuItem(label = name)
			menu.add(menuitem)
			if isinstance(content, list):
				submenu = Gtk.Menu()
				menuitem.set_submenu(submenu)
				self.add_sketches_to_menu(submenu, content)
			else:
				menuitem.connect('activate', self.open_gremlin_with_file, content)

	def open_gremlin_with_file (self, menuitem, file_):
		subprocess.Popen(["./src/main.py", file_])

	def about_activated (self, menuitem):
		dialog = self.builder.get_object('aboutdialog1')
		dialog.run()
		dialog.hide()

	def show_message (self, message):
		dialog = Gtk.MessageDialog(self.window,
									0,
									Gtk.MessageType.ERROR,
									Gtk.ButtonsType.CLOSE,
									str(message))
		dialog.run()
		dialog.destroy()


