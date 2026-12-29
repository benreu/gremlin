# view_log.py
#
# Copyright (C) 2016 - reuben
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

UI_FILE = "src/view_log.ui"

parent = None
builder = None

#for some odd reason, self (instance) variables get lost
#therefore we use file variables

class ViewLogGUI:
	def __init__(self):

		global builder
		builder = Gtk.Builder()
		builder.add_from_file(UI_FILE)
		builder.connect_signals(self)
		
		self.window = builder.get_object('window1')
		self.window.show_all()


	def focus (self, window, event):
		try:
			with open ("./log.txt", 'r') as f:
				log_text = f.read()
		except FileNotFoundError:
			log_text = "There is no log. It is only written when Gremlin is started with run.sh"
		builder.get_object("textbuffer1").set_text(log_text)










		
