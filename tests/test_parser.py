"""Gremlin syntax to Arduino C++ (src/parser.py). Needs no display."""
import os
import tempfile
import unittest

from harness import known_bug
import parser


class Buffer:
	"the three Gtk.TextBuffer methods the parser uses"
	def __init__(self, text):
		self.text = text

	def get_start_iter(self):
		return None

	get_end_iter = get_start_iter

	def get_text(self, start, end, include_hidden):
		return self.text


def convert(*lines):
	handle, path = tempfile.mkstemp(suffix = '.ino')
	os.close(handle)
	try:
		result = parser.create_arduino_file(Buffer('\n'.join(lines)), path)
		if result is not True:
			raise ValueError(result)
		with open(path) as f:
			return f.read()
	finally:
		os.remove(path)


def body(*lines):
	"convert lines as the body of loop() and return the stripped output lines"
	code = convert('void loop():', *['\t' + line for line in lines])
	return [line.strip() for line in code.splitlines()]


class Working(unittest.TestCase):
	def test_function_and_semicolon(self):
		self.assertEqual(convert('void loop():', '\tx()'), 'void loop(){\n\tx();\n}\n')

	def test_every_supported_return_type(self):
		for type_ in ('void', 'int', 'bool', 'float', 'long'):
			self.assertIn('%s f(){' % type_, convert(type_ + ' f():', '\tx()'))

	def test_control_structures(self):
		self.assertIn('if(a == 1) {', body('if a == 1:', '\tx()'))
		self.assertIn('while(a < 1) {', body('while a < 1:', '\tx()'))
		self.assertIn('for(int i = 0; i<8; i++) {', body('for int i = 0; i<8; i++:', '\tx()'))
		self.assertIn('else{', body('if a:', '\tx()', 'else:', '\ty()'))

	def test_trailing_comment_stays_a_comment(self):
		self.assertIn('x() ;// note', body('x() // note'))

	def test_preprocessor_line_is_untouched(self):
		self.assertEqual(convert('#include <Wire.h>'), '#include <Wire.h>\n')

	def test_unexpected_indent_is_reported_with_its_line(self):
		with self.assertRaisesRegex(ValueError, 'on line 2'):
			convert('x()', '\ty()')

	def test_sample_sketch_has_balanced_braces(self):
		with open('untitled.gremlin') as f:
			code = convert(*f.read().split('\n'))
		self.assertEqual(code.count('{'), code.count('}'))


class KnownBugs(unittest.TestCase):
	@known_bug('P1')
	def test_colon_in_string(self):
		self.assertIn('print("Temp: ");', body('print("Temp: ")'))

	@known_bug('P1')
	def test_url_in_string(self):
		self.assertIn('print("http://x");', body('print("http://x")'))

	@known_bug('P1')
	def test_hash_in_string(self):
		self.assertIn('print("#1");', body('print("#1")'))

	@known_bug('P1')
	def test_brace_in_string(self):
		self.assertEqual(body('print("{")').count('}'), 1)

	@known_bug('P2')
	def test_blank_line_in_function(self):
		self.assertIn('y();', convert('void loop():', '\tx()', '', '\ty()'))

	@known_bug('P3')
	def test_other_return_types(self):
		for type_ in ('uint8_t', 'unsigned long', 'String', 'char'):
			self.assertIn('%s f(){' % type_, convert(type_ + ' f():', '\tx()'))

	@known_bug('P4')
	def test_ternary(self):
		self.assertIn('x = a ? 1 : 2;', body('x = a ? 1 : 2'))

	@known_bug('P4')
	def test_switch(self):
		self.assertRegex('\n'.join(body('switch x:', '\tcase 1:', '\t\ty()')), r'switch ?\(x\) ?\{')

	@known_bug('P5')
	def test_colon_in_trailing_comment(self):
		self.assertIn('if(a) { // note: b', body('if a: // note: b', '\tx()'))

	@known_bug('P5')
	def test_name_ending_in_for(self):
		self.assertIn('if(waitfor == 1) {', body('if waitfor == 1:', '\tx()'))

	@known_bug('P6')
	def test_block_comment(self):
		self.assertIn('x();', convert('/*', ' * Author: me', ' */', 'void f():', '\tx()'))


if __name__ == '__main__':
	unittest.main()
