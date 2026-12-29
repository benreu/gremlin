# preferences.py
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

from gi.repository import Gtk
import configparser, os

UI_FILE = "src/preferences.ui"
INI_FILE = "./preferences.ini"

def load ():
	"returns the folder of arduino-cli and the folder of the sketches"
	config = configparser.ConfigParser(interpolation = None)
	config.read(INI_FILE)
	return (config.get('paths', 'toolpath', fallback = os.path.expanduser('~/arduino')), 
			config.get('paths', 'filepath', fallback = os.path.expanduser('~')))

def save (toolpath, filepath):
	config = configparser.ConfigParser(interpolation = None)
	config.read(INI_FILE)
	if not config.has_section('paths'):
		config.add_section('paths')
	config.set('paths', 'toolpath', toolpath)
	config.set('paths', 'filepath', filepath)
	with open(INI_FILE, 'w') as f:
		config.write(f)

class PreferencesGUI:
	def __init__ (self, parent):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		
		self.parent = parent
		self.toolpath, self.filepath = load()
		self.builder.get_object('toolpath_button').set_filename(self.toolpath)
		self.builder.get_object('filepath_button').set_filename(self.filepath)

		self.window = self.builder.get_object('window')
		self.window.set_transient_for(parent.window)
		self.window.show_all()

	def cancel_clicked (self, button):
		self.window.destroy()

	def save_clicked (self, button):
		# nothing is selected when the saved folder does not exist
		toolpath = self.builder.get_object('toolpath_button').get_filename() or self.toolpath
		filepath = self.builder.get_object('filepath_button').get_filename() or self.filepath
		try:
			save(toolpath, filepath)
		except OSError as e:
			self.parent.show_message(e)
			return
		self.window.destroy()
		self.parent.load_preferences()
