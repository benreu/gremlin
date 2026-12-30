# terminal.py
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

from gi.repository import Gtk, Gdk, Vte

class Terminal (Vte.Terminal):
	"""Shows the output of the programs. The text can be copied by keyboard and
	with a menu on the right mouse button."""

	def __init__ (self):
		Vte.Terminal.__init__(self)
		self.set_scroll_on_output(True)
		self.connect('key-press-event', self.key_pressed)
		self.connect('button-press-event', self.button_pressed)
		self.menu = Gtk.Menu()
		self.copy_item = Gtk.MenuItem.new_with_label('Copy')
		self.copy_item.connect('activate', lambda item: self.copy_selection())
		select_item = Gtk.MenuItem.new_with_label('Select all')
		select_item.connect('activate', lambda item: self.select_all())
		self.menu.append(self.copy_item)
		self.menu.append(select_item)
		self.menu.show_all()
		self.menu.attach_to_widget(self)

	def copy_selection (self):
		if self.get_has_selection():
			self.copy_clipboard_format(Vte.Format.TEXT)

	def key_pressed (self, terminal, event):
		"""Ctrl+C interrupts the program, which can ruin a chip that is being
		written. Copy instead when text is selected, and always with Shift."""
		control, shift = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK
		modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
		if Gdk.keyval_to_lower(event.keyval) != Gdk.KEY_c or\
				modifiers not in (control, control | shift):
			return False
		if modifiers == control and not self.get_has_selection():
			return False
		self.copy_selection()
		return True

	def button_pressed (self, terminal, event):
		if not event.triggers_context_menu():
			return False
		self.copy_item.set_sensitive(self.get_has_selection())
		self.menu.popup_at_pointer(event)
		return True
