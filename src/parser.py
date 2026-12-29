# parser.py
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

"""Converts Gremlin syntax to Arduino C++.

Gremlin is C++ with blocks as in Python: a line that ends with a colon starts a
block, the lines in it have one more tab. Semicolons and the parentheses around 
conditions are optional.

Line numbers do not change, so the line in a compiler error is the line in the
editor. For that reason closing braces go on empty lines, or behind the code.
"""

from gi.repository import Gtk
import re

UI_FILE = "src/parser.ui"

STRING_OR_COMMENT = re.compile(r'''//.*|/\*.*?(\*/|$)|"(\\.|[^"\\])*"?|'(\\.|[^'\\])*'?''')
SINGLE_COLON = re.compile(r'(?<!:):(?!:)')
CONDITION = re.compile(r'(else\s+if|if|while|for|switch)\b')
CASE = re.compile(r'(case\b|default\s*:)')
ACCESS = re.compile(r'(public|private|protected)\s*:')
TEMPLATE = r'template\s*<[^()]*>\s*'
TYPE = re.compile(r'(%s)?(typedef\s+)?(struct|class|union|enum)\b' % TEMPLATE)

class ParseError (Exception):
	def __init__ (self, message, line_index):
		Exception.__init__(self, "%s\non line %s." % (message, line_index + 1))

class Block:
	def __init__ (self, end = '}', separator = ';', is_do = False):
		self.end = end				# what closes it
		self.separator = separator	# what follows each statement in it
		self.is_do = is_do

def hide_text (lines):
	"""Returns the lines without comments and the contents of strings, which can
	look like code. Everything else stays in the same column."""
	hidden_lines = []
	in_comment = False
	def hide (match):
		nonlocal in_comment
		text = match.group()
		if text[0] in '"\'':
			return text[0] + '_' * (len(text) - 1)
		if text.startswith('/*') and match.group(1) == '':
			in_comment = True
		return ' ' * len(text)
	for line in lines:
		start = 0
		if in_comment:
			end = line.find('*/')
			if end == -1:
				hidden_lines.append(None) # nothing can be added to this line
				continue
			start = end + 2
			in_comment = False
		hidden_lines.append(' ' * start + STRING_OR_COMMENT.sub(hide, line[start:]))
	return hidden_lines

def get_beginning_tabs (line):
	return len(line) - len(line.lstrip('\t'))

def get_depths (code):
	"for each character, the number of brackets around it"
	depth = 0
	depths = []
	for character in code:
		if character in ')]}':
			depth -= 1
		depths.append(depth)
		if character in '([{':
			depth += 1
	return depths, depth

def is_incomplete (code, separator):
	"whether the statement continues on the next line"
	code = code.rstrip()
	if get_depths(code)[1] > 0 or code.endswith('\\'):
		return True
	if re.match(TEMPLATE + '$', code.strip()):
		return True
	if code.endswith(':'): # only in the middle of a ? b : c
		return code.count('?') >= len(SINGLE_COLON.findall(code)) and '?' in code
	if code.endswith(('++', '--')) or separator == ',':
		return False
	return code.endswith(tuple(',+-*/%&|^=?<'))

def is_in_parentheses (code):
	code = code.strip()
	return code.startswith('(') and code.endswith(')') and 0 not in get_depths(code)[0][1:-1]

def find_block_colon (code, keyword_end):
	"""position of the colon in "if a: b()", or -1. It is not the one in a::b,
	in a ? b : c or between brackets"""
	depths = get_depths(code)[0]
	colons = [match.start() for match in SINGLE_COLON.finditer(code, keyword_end) 
										if depths[match.start()] == 0]
	if re.match(r'for\b[^(;]*:', code) and ';' not in code[:colons[0]]:
		colons = colons[1:] # for int a : list: b()
	for colon in colons:
		before = code[keyword_end:colon]
		if before.count('?') <= len(SINGLE_COLON.findall(before)):
			return colon
	return -1

class Converter:
	def __init__ (self, text):
		self.lines = text.split('\n')
		self.hidden = hide_text(self.lines)
		self.blocks = []
		self.closed_do = False
		self.empty_lines = []		# since the last code
		self.code_end = None		# line and column of the last code
		self.conditional_levels = []	# number of blocks at each #if

	def convert (self):
		index = 0
		while index < len(self.lines):
			hidden = self.hidden[index]
			if hidden == None or hidden.strip() == '':
				if self.lines[index].strip() == '' and hidden != None:
					self.empty_lines.append(index)
				index += 1
			elif hidden.strip().startswith('#'):
				index = self.convert_preprocessor(index)
			else:
				index = self.convert_statement(index)
		ends = self.close_blocks(0)
		if ends != '':
			self.lines.append(ends)
		code = '\n'.join(self.lines)
		return code if code.endswith('\n') else code + '\n'

	def close_blocks (self, level):
		"""Close blocks until level are left. Returns the braces for which there is 
		no place before the next line."""
		self.closed_do = False
		ends = []
		while len(self.blocks) > level:
			block = self.blocks.pop()
			self.closed_do = block.is_do
			if block.end == '':
				continue
			if len(self.empty_lines) > 0:
				index = self.empty_lines[0]
				if len(self.empty_lines) > 1: # otherwise all go on the same line
					self.empty_lines.pop(0)
				if self.lines[index].strip() == '':
					self.lines[index] = '\t' * len(self.blocks) + block.end
				else:
					self.lines[index] += ' ' + block.end
			elif self.code_end == None:
				ends.append(block.end)
			else:
				index, column = self.code_end
				line = self.lines[index]
				self.lines[index] = line[:column] + ' ' + block.end + line[column:]
				self.code_end = (index, column + len(block.end) + 1)
		return ' '.join(ends)

	def convert_preprocessor (self, index):
		"""These lines stay as they are, but it matters which side of an #ifdef a 
		closing brace is on. They may have less tabs than the code around them."""
		first = index
		while self.lines[index].endswith('\\') and index + 1 < len(self.lines):
			index += 1
		index += 1
		name = re.match(r'#\s*(\w*)', self.hidden[first].strip()).group(1)
		if name in ('else', 'elif', 'endif') and len(self.conditional_levels) > 0:
			level = self.conditional_levels[-1]
			if name == 'endif':
				self.conditional_levels.pop()
		else:
			level = get_beginning_tabs(self.lines[first])
			for hidden, line in zip(self.hidden[index:], self.lines[index:]):
				if hidden != None and hidden.strip() != '' and hidden.strip()[0] != '#':
					level = max(level, get_beginning_tabs(line))
					break
			level = min(level, len(self.blocks))
			if name.startswith('if'):
				self.conditional_levels.append(level)
		ends = self.close_blocks(level)
		if ends != '': # the only case that adds a line
			self.lines.insert(first, ends)
			self.hidden.insert(first, ends)
			index += 1
		self.empty_lines = []
		self.code_end = None # that would be on the other side of this line
		return index

	def convert_statement (self, first):
		tabs = get_beginning_tabs(self.lines[first])
		if self.lines[first].startswith(' ') and (self.blocks or 
										self.hidden[first].rstrip().endswith(':')):
			raise ParseError("Syntax error! line starts with space", first)
		if tabs > len(self.blocks):
			raise ParseError("Indentation error! please check your indentation,\n"
							"or if the line before needs a : at the end", first)
		ends = self.close_blocks(tabs)
		separator = self.blocks[-1].separator if self.blocks else ';'
		# the whole statement, as it is and without strings and comments
		last = first
		code = self.hidden[first]
		while is_incomplete(code, separator):
			last += 1
			if last == len(self.lines):
				raise ParseError("Syntax error! a closing bracket or the rest of "
								"the code is missing", first)
			hidden = self.hidden[last]
			if hidden == None or hidden.strip().startswith('#'):
				hidden = ' ' * len(self.lines[last])
			code += '\n' + hidden
		text = '\n'.join(self.lines[first:last + 1])
		start = len(code) - len(code.lstrip())
		end = len(code.rstrip())
		before, after = text[:start], text[end:]
		if ends != '':
			before += ends + ' '
		text, block = self.convert_code(text[start:end], code[start:end], separator, first)
		if block != None:
			self.blocks.append(block)
		self.lines[first:last + 1] = (before + text + after).split('\n')
		column = len((before + text).split('\n')[-1])
		self.code_end = (last, column)
		self.empty_lines = []
		return last + 1

	def convert_code (self, text, code, separator, index):
		"""Convert one statement, code is text without strings and comments. 
		Returns the new text, and the block when it starts one."""
		condition = CONDITION.match(code)
		if code.endswith(':') and not code.endswith('::'):
			start = text[:-1].rstrip(' \t')
			if condition:
				return self.add_parentheses(start, code[:-1], condition.end(), index) + ' {', Block()
			if CASE.match(code):
				return start + ': {', Block()
			if ACCESS.match(code):
				return text, Block(end = '')
			if TYPE.match(code) and not start.endswith(')'):
				is_enum = 'enum' in TYPE.match(code).group()
				return start + ' {', Block('};', ',' if is_enum else ';')
			if re.match(r'\w+$', start) and start not in ('else', 'do', 'try'):
				return text, None # label for goto
			return start + ' {', Block(is_do = start == 'do')
		keyword = condition or CASE.match(code) or ACCESS.match(code) or re.match(r'(else|do)\b', code)
		if keyword:
			name = keyword.group().rstrip(' \t:')
			colon = find_block_colon(code, len(name))
			if colon != -1: # the block is on the same line
				start, block = self.convert_code(text[:colon + 1], code[:colon + 1], separator, index)
				skip = len(code[colon + 1:]) - len(code[colon + 1:].lstrip())
				rest = text[colon + 1 + skip:]
				rest, inner = self.convert_code(rest, code[colon + 1 + skip:], ';', index)
				return ' '.join((start, rest, block.end)).rstrip(), None
			if condition and name == 'while' and self.closed_do:
				code = code.rstrip('; ')
				return self.add_parentheses(text[:len(code)], code, len(name), index) + ';', None
			# otherwise only plain C++ is possible, such as: if (a) b()
			rest = code[len(name):].strip()
			if rest == '' or name == 'case' or \
					condition and (rest[0] != '(' or is_in_parentheses(rest)):
				raise ParseError("Syntax error! : is missing after '%s'" % name, index)
		return self.end_statement(text, code, separator), None

	def add_parentheses (self, text, code, keyword_end, index):
		"if a  to  if (a)"
		condition = code[keyword_end:]
		if condition.strip() == '':
			raise ParseError("Syntax error! nothing follows '%s'" % code.strip(), index)
		if is_in_parentheses(condition):
			return text
		return text[:keyword_end] + ' (' + text[keyword_end:].strip(' \t') + ')'

	def end_statement (self, text, code, separator):
		if code.endswith(separator):
			return text
		if code.endswith('}'):
			# a block in C++ ends without semicolon, a list of values with one
			depths = get_depths(code)[0]
			start = max([i for i in range(len(code)) if code[i] == '{' and depths[i] == 0] + [0])
			if re.search(r'(^|\)|\b(else|do|try|const))$', code[:start].rstrip()):
				return text
		return text + separator

def find_functions (text):
	"returns (name, line index) of the functions and types in the code"
	functions = []
	for index, code in enumerate(hide_text(text.split('\n'))):
		if code == None or code[0:1] in ('', '\t', ' ') or not code.rstrip().endswith(':'):
			continue
		match = re.search(r'([\w:~]+)\s*\(', code) or \
				re.match(TYPE.pattern + r'\s+(?:class\s+)?(?P<name>\w+)', code)
		if match:
			functions.append((match.groupdict().get('name') or match.group(1), index))
	return functions

def convert (text):
	"returns the Arduino code, or raises ParseError"
	return Converter(text).convert()

def create_arduino_file (textbuffer, file_):
	"returns True, or the error message"
	text = textbuffer.get_text(textbuffer.get_start_iter(), textbuffer.get_end_iter(), True)
	try:
		code = convert(text)
		with open(file_, 'w') as f:
			f.write (code)
	except Exception as e:
		return str(e)
	return True

def view_code (file_):
	builder = Gtk.Builder()
	builder.add_from_file(UI_FILE)
	f = open(file_, 'r')
	code = f.read ()
	f.close ()
	builder.get_object('textbuffer1').set_text(code)
	window = builder.get_object('window1')
	window.show_all()

def code_window_delete (window, event):
	window.hide()
	return True
