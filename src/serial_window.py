# serial_window.py
#
# Copyright (C) 2017 - reuben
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


from gi.repository import Gtk, GObject, GLib
from multiprocessing import Queue, Process
from queue import Empty
from subprocess import Popen, PIPE, STDOUT
import codecs, io
import serial

UI_FILE = "src/serial_window.ui"

def create_decoder ():
	"""Converts the received bytes to text. When a character or line end is split
	between two reads, the first part is kept until the rest comes."""
	utf8_decoder = codecs.getincrementaldecoder('utf-8')(errors = 'replace')
	return io.IncrementalNewlineDecoder(utf8_decoder, translate = True)

class SerialWindowGUI:
	halted = False	# during an upload, or when the connection is lost

	def __init__(self, parent):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.parent = parent
		
		self.serial_buffer = self.builder.get_object('textbuffer1')
		self.serial_buffer.set_text('')
		self.timeout_id = None
		self.com_port = parent.com_port
		self.show_serial_monitor ()
		self.window = self.builder.get_object('serial_window')
		self.window.show_all()
		# the visible part gets smaller when the message about the connection shows
		adj = self.builder.get_object('scrolledwindow3').get_vadjustment()
		adj.connect('notify::page-size', lambda *args: GLib.idle_add(self.scroll_to_bottom))

	def present (self):
		self.window.present()

	def destroy (self):
		self.close_port()
		self.parent.serial_instance = None
		self.window.destroy()
	
	def serial_window_delete_event (self, window, event): #window close button clicked
		self.destroy()

	def serial_baud_rate_combo_changed (self, combobox):
		if not self.halted: # otherwise it is used after the upload
			self.reopen_port()

	def flushInput (self):
		self.ser.flushInput ()

	def close_port (self):
		if self.timeout_id:
			GLib.source_remove(self.timeout_id)
			self.timeout_id = None
			self.ser.close()

	def reopen_port (self):
		"with other settings, or after an upload"
		self.halted = False
		self.close_port()
		try:
			self.show_serial_monitor()
		except OSError as e: # SerialException is one, the port may be gone
			self.destroy()
			self.parent.show_message(e)

	def show_serial_monitor (self):
		"opening the port resets the Arduino, never do this during an upload"
		baud_rate = self.builder.get_object('comboboxtext3').get_active_id()
		self.ser = serial.Serial(self.com_port, baud_rate)
		self.decoder = create_decoder()
		if self.ser.inWaiting () > 0:
			self.ser.flushInput ()
		self.timeout_id = GLib.timeout_add(10, self.retrieve_serial)
		self.builder.get_object('comboboxtext3').set_sensitive(True)
		self.builder.get_object('textview1').set_visible(True)

	def halt_serial_monitor (self):
		"an upload needs the port, call reopen_port() after it"
		self.halted = True
		self.close_port()
		self.serial_buffer.set_text('')
		self.builder.get_object('textview1').set_visible(False)
		self.builder.get_object('connection_bar').set_visible(False)
		
	def connection_lost (self, error):
		"the window stays open, to read and copy what was received"
		self.halted = True
		self.close_port()
		self.builder.get_object('comboboxtext3').set_sensitive(False)
		# not in a dialog, nothing can be copied while one is open
		self.builder.get_object('connection_label').set_label(
						"Lost the connection to %s: %s\nTo connect again, close this "
						"window and open it again." % (self.com_port, error))
		self.builder.get_object('connection_bar').set_visible(True)

	def scroll_to_bottom (self):
		if self.parent.serial_instance != self: # closed in the meantime
			return
		if self.builder.get_object('checkbutton1').get_active() == True:
			sw = self.builder.get_object('scrolledwindow3')
			adj = sw.get_vadjustment()
			adj.set_value(adj.get_upper() - adj.get_page_size())
		

	def retrieve_serial (self):
		try:
			while self.ser.inWaiting () > 0:
				text = self.decoder.decode(self.ser.read(self.ser.inWaiting()))
				text = text.replace('\0', '\ufffd') # GTK stops at a zero
				end_iter = self.serial_buffer.get_end_iter()
				self.serial_buffer.insert (end_iter, text, -1)
		except OSError as e: # the Arduino was unplugged
			self.connection_lost(e)
			return False
		GLib.idle_add (self.scroll_to_bottom)
		return True

		
