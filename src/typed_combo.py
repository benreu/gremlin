# typed_combo.py
#
# Copyright (C) 2026 - reuben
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

from gi.repository import Gtk, GLib, Gdk
import unicodedata

def simplify (text):
	"for comparing names: without capitals and accents, Yún is also found as yun"
	text = unicodedata.normalize('NFKD', text)
	text = ''.join(letter for letter in text if not unicodedata.combining(letter))
	return text.casefold().strip()

class TypedCombo:
	"""Find a row of a GtkComboBox by typing part of its name.

	The .ui file has the combo with an entry, an id-column and a completion. The
	names are in column 0. The window passes on the signals of these widgets.

	Typing never selects a row, `ATmega8` is on the way to `ATmega88`. Enter,
	leaving the box, a suggestion and the list do. Do not start anything that
	depends on the selection while is_settled() is False."""
	selected_id = None
	selected_name = ''

	def __init__ (self, combo):
		self.combo = combo
		self.entry = combo.get_child()
		self.entry.get_completion().set_match_func(self.is_match)

	def is_match (self, completion, text, row):
		"whether to suggest this row"
		return simplify(text) in simplify(self.combo.get_model()[row][0])

	def match_selected (self, model, row):
		self.combo.set_active_id(model[row][self.combo.get_id_column()])
		return True

	def changed (self):
		"""Call this when the combo has changed, which is also after every letter
		typed. Returns True if another row was selected."""
		self.entry.override_color(Gtk.StateFlags.NORMAL, None)
		row = self.combo.get_active_iter()
		if row == None or self.combo.get_active_id() == self.selected_id:
			return False
		self.selected_id = self.combo.get_active_id()
		self.selected_name = self.combo.get_model()[row][0]
		return True

	def is_settled (self):
		"whether the box shows the selected row, or nothing when there is none"
		return self.get_text() == self.selected_name

	def get_text (self):
		return self.entry.get_text().strip()

	def clear (self):
		"nothing is selected any more"
		self.selected_id = None
		self.selected_name = ''
		self.combo.set_active(-1)
		self.entry.set_text('')

	def focus_changed (self):
		"this is not called when the user switches to another window"
		if self.entry.is_focus():
			return
		event = Gtk.get_current_event()
		clicked = event != None and event.type != Gdk.EventType.KEY_PRESS
		# later, because selecting a row can open a dialog, but before redrawing
		# and before the mouse button is released
		GLib.idle_add(self.left, clicked, priority = GLib.PRIORITY_DEFAULT)

	def left (self, clicked):
		# The entry also loses the focus when the window closes, and when a
		# program starts and the selection must not change until it has ended.
		if not self.entry.get_mapped() or not self.combo.is_sensitive():
			return False
		# The click on a button is not finished yet. With another selection it
		# would do something else than what was on the screen when it was clicked.
		# The button has to check is_settled().
		if not clicked or type(self.entry.get_toplevel().get_focus()) != Gtk.Button:
			self.select_typed()
		return False

	def select_typed (self):
		"""Select the row that was typed. Part of the name is enough if no other
		row has it, otherwise the text turns red."""
		text = simplify(self.entry.get_text())
		if text == '':
			if self.selected_id != None:
				self.combo.set_active_id(self.selected_id)
			return
		id_column = self.combo.get_id_column()
		rows = [(simplify(row[0]), row[id_column]) for row in self.combo.get_model()]
		matches = [id_ for name, id_ in rows if name == text] or\
					[id_ for name, id_ in rows if text in name]
		if len(matches) == 1:
			self.combo.set_active_id(matches[0])
		else:
			self.entry.override_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(1,0,0,1))
