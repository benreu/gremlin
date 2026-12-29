"""Gremlin syntax to Arduino C++ (src/parser.py). Needs no display."""
import re
import unittest

import harness
import parser


def convert(*lines):
	return parser.convert('\n'.join(lines))


class ParserTestCase(unittest.TestCase):
	def assertBody(self, lines, expected):
		"convert lines as the body of loop() and compare it with the expected lines"
		code = convert('void loop ():', *['\t' + line for line in lines + ['end()']], '')
		code = code.split('\n')
		self.assertEqual(code[0], 'void loop () {')
		self.assertEqual(code[-3:], ['\tend();', '}', ''])
		self.assertEqual([line[1:] for line in code[1:-3]], expected)

	def assertError(self, message, line, *lines):
		with self.assertRaisesRegex(parser.ParseError, '(?s)%s.*on line %d\\.' % (message, line)):
			convert(*lines)


class Statements(ParserTestCase):
	def test_semicolon(self):
		self.assertBody(['x()', 'int a = 1', 'y();', 'i++'], ['x();', 'int a = 1;', 'y();', 'i++;'])

	def test_comments(self):
		self.assertBody(['x() // a: b', '// if a:', 'y() /* c: */', '/* d */ z()'], 
						['x(); // a: b', '// if a:', 'y(); /* c: */', '/* d */ z();'])

	def test_strings_are_not_code(self):
		for text in ('"Temp: "', '"http://x"', '"#1"', '"{"', '"}"', '"(["', r'"\":"', "':'", "'\"'", r"'\''", '"/*"'):
			with self.subTest(text = text):
				self.assertBody(['print(%s)' % text], ['print(%s);' % text])
				self.assertBody(['if a == %s: // b' % text, '\tx()'], 
								['if (a == %s) { // b' % text, '\tx(); }'])

	def test_ternary(self):
		self.assertBody(['x = a ? 1 : 2', 'return a ? b : c'], ['x = a ? 1 : 2;', 'return a ? b : c;'])
		self.assertBody(['if a ? b : c:', '\tx()'], ['if (a ? b : c) {', '\tx(); }'])
		self.assertBody(['x = a ? b :', '\t\tc'], ['x = a ? b :', '\t\tc;'])

	def test_several_lines(self):
		self.assertBody(['f(a, // first', '\t\tb)', 'y()'], ['f(a, // first', '\t\tb);', 'y();'])
		self.assertBody(['x = a +', '\tb', 'y()'], ['x = a +', '\tb;', 'y();'])
		self.assertBody(['x = a \\', '+ b', 'y()'], ['x = a \\', '+ b;', 'y();'])
		self.assertBody(['if (a &&', '\t\t\tb):', '\ty()'], ['if (a &&', '\t\t\tb) {', '\ty(); }'])
		self.assertEqual(convert('int a[] = {', '\t1, // one', '', '\t2', '}', 'int b'), 
						'int a[] = {\n\t1, // one\n\n\t2\n};\nint b;\n')

	def test_scope_and_bit_field(self):
		self.assertBody(['A::b()', 'x = A::c'], ['A::b();', 'x = A::c;'])
		self.assertEqual(convert('struct s:', '\tint a : 3'), 'struct s {\n\tint a : 3; };\n')

	def test_preprocessor(self):
		self.assertEqual(convert('#include <Wire.h>', '#define A(x) \\', '  x ? 1 : 2', 'int a'), 
						'#include <Wire.h>\n#define A(x) \\\n  x ? 1 : 2\nint a;\n')

	def test_plain_cpp(self):
		for code in ('void f () {\n\tx();\n\tif (a) {\n\t\ty();\n\t}\n}', 'if (a) b();', 'while (a) b();', 
					'if (a) { b(); } else { c(); }', 'else b();', 'struct s { int a; };', 'for (;;) x();'):
			with self.subTest(code = code):
				self.assertEqual(parser.convert(code), code + '\n')
		self.assertEqual(convert('if (a) b()'), 'if (a) b();\n')
		self.assertEqual(convert('struct s { int a; }'), 'struct s { int a; };\n')


class Blocks(ParserTestCase):
	def test_functions_of_any_type(self):
		for head in ('void f ()', 'unsigned long f (int a, char b)', 'uint8_t* f()', 'String f ()', 
					'static const char *f()', 'ISR (TIMER1_OVF_vect)', 'A::A () : b(1)', 'A::~A ()', 
					'template <typename T> T f (T a)'):
			with self.subTest(head = head):
				self.assertEqual(convert(head + ':', '\tx()'), head + ' {\n\tx(); }\n')
		self.assertEqual(convert('template <class T>', 'T f (T a):', '\tx()'), 
						'template <class T>\nT f (T a) {\n\tx(); }\n')

	def test_conditions_get_parentheses_when_needed(self):
		for given, expected in (('if a', 'if (a)'), ('if (a)', 'if (a)'), ('if(a)', 'if(a)'), 
								('if (a) && (b)', 'if ((a) && (b))'), ('if a  ', 'if (a)'),
								('while !a', 'while (!a)'), ('switch a', 'switch (a)'), 
								('for int i = 0; i < 3; i++ ', 'for (int i = 0; i < 3; i++)'), 
								('for (int i = 0; i < 3; i++)', 'for (int i = 0; i < 3; i++)'), 
								('for int a : list', 'for (int a : list)'), 
								('if waitfor == 1', 'if (waitfor == 1)'), ('if elapsed_while', 'if (elapsed_while)')):
			with self.subTest(given = given):
				self.assertBody([given + ':', '\tx()'], [expected + ' {', '\tx(); }'])

	def test_else(self):
		self.assertBody(['if a:', '\tx()', 'else if b:', '\ty()', 'else :', '\tz()', 'w()'], 
						['if (a) {', '\tx(); }', 'else if (b) {', '\ty(); }', 'else {', '\tz(); }', 'w();'])

	def test_names_that_start_like_a_keyword(self):
		self.assertBody(['do_it()', 'format()', 'iffy = 1', 'default_a = 2', 'case_b = 3', 'elsewhere()'], 
						['do_it();', 'format();', 'iffy = 1;', 'default_a = 2;', 'case_b = 3;', 'elsewhere();'])

	def test_block_on_the_same_line(self):
		self.assertBody(['if a: x()', 'else: y(); z()', 'if a: if b: x() // c'], 
						['if (a) { x(); }', 'else { y(); z(); }', 'if (a) { if (b) { x(); } } // c'])
		self.assertBody(['if a ? b : c: x()', 'if A::b: x()', 'while a: b = c ? 1 : 2'], 
						['if (a ? b : c) { x(); }', 'if (A::b) { x(); }', 'while (a) { b = c ? 1 : 2; }'])
		self.assertBody(['for int i = 0; i < 3; i++: x()', 'for (int i = 0; i < 3; i++): x()', 
						'for int a : b: x()', 'for (int a : b): x()'], 
						['for (int i = 0; i < 3; i++) { x(); }', 'for (int i = 0; i < 3; i++) { x(); }', 
						'for (int a : b) { x(); }', 'for (int a : b) { x(); }'])

	def test_switch(self):
		self.assertBody(['switch a:', '\tcase 1:', "\tcase ':':", '\t\tx()', '\t\tbreak', '\tcase A::b: y()', '\tdefault:', '\t\tz()'], 
						['switch (a) {', '\tcase 1: { }', "\tcase ':': {", '\t\tx();', '\t\tbreak; }', 
						'\tcase A::b: { y(); }', '\tdefault: {', '\t\tz(); } }'])

	def test_do_while(self):
		self.assertBody(['do:', '\tx()', 'while a < 3', 'y()'], ['do {', '\tx(); }', 'while (a < 3);', 'y();'])
		self.assertBody(['do:', '\tx()', 'while (a);'], ['do {', '\tx(); }', 'while (a);'])

	def test_types(self):
		self.assertEqual(convert('struct s:', '\tint a', '\tint f ():', '\t\treturn a', '', 's b = {1}'), 
						'struct s {\n\tint a;\n\tint f () {\n\t\treturn a;\n\t} };\ns b = {1};\n')
		self.assertEqual(convert('enum e:', '\tA', '\tB = 2, // b', '\tC, D', '', 'int x'), 
						'enum e {\n\tA,\n\tB = 2, // b\n\tC, D,\n};\nint x;\n')
		self.assertEqual(convert('enum class e : uint8_t:', '\tA'), 'enum class e : uint8_t {\n\tA, };\n')
		self.assertEqual(convert('class a : public b:', '\tpublic:', '\t\tint c', '\tprivate:', '\tint d'), 
						'class a : public b {\n\tpublic:\n\t\tint c;\n\tprivate:\n\tint d; };\n')

	def test_empty_block(self):
		self.assertEqual(convert('void f ():', 'void g ():', '\t// nothing'), 'void f () { }\nvoid g () { }\n\t// nothing\n')


class Layout(ParserTestCase):
	def test_empty_lines_and_comments_do_not_end_a_block(self):
		self.assertBody(['x()', '', '\t', 'y()'], ['x();', '', '\t', 'y();'])
		self.assertEqual(convert('void f ():', '\tx()', '', '// note', '/*', ' * Author: me', '', ' */', '\ty()', ''), 
						'void f () {\n\tx();\n\n// note\n/*\n * Author: me\n\n */\n\ty();\n}\n')

	def test_braces_go_on_empty_lines_or_behind_the_code(self):
		self.assertEqual(convert('void f ():', '\tif a:', '\t\tx() // b', 'int c'), 
						'void f () {\n\tif (a) {\n\t\tx(); } } // b\nint c;\n')
		self.assertEqual(convert('void f ():', '\tif a:', '\t\tx()', '', '', 'int c'), 
						'void f () {\n\tif (a) {\n\t\tx();\n\t}\n}\nint c;\n')

	def test_braces_stay_on_the_right_side_of_ifdef(self):
		for lines, expected in (
				# inside a function
				(['void f ():', '\t#ifdef A', '\tx()', '\t#endif', 'int b'], 
				'void f () {\n\t#ifdef A\n\tx();\n\t#endif\n} int b;\n'),
				(['void f ():', '\ta()', '#ifdef A', '\tx()', '#else', '\ty()', '#endif', '', 'int b'], 
				'void f () {\n\ta();\n#ifdef A\n\tx();\n#else\n\ty();\n#endif\n}\nint b;\n'),
				# around a function
				(['void f ():', '\tx()', '#ifdef A', 'void g ():', '\ty()', '#endif', 'int b'], 
				'void f () {\n\tx(); }\n#ifdef A\nvoid g () {\n\ty(); }\n#endif\nint b;\n'),
				# there is no other place than a new line
				(['void f ():', '\t#ifdef A', '\tx()', '\t#endif', '#ifdef B', 'int b', '#endif'], 
				'void f () {\n\t#ifdef A\n\tx();\n\t#endif\n}\n#ifdef B\nint b;\n#endif\n'),
				(['void f ():', '\t#ifdef A', '\tx()', '\t#endif'], 
				'void f () {\n\t#ifdef A\n\tx();\n\t#endif\n}\n')):
			with self.subTest(lines = lines):
				self.assertEqual(convert(*lines), expected)

	def test_line_numbers_do_not_change(self):
		with open('untitled.gremlin') as f:
			lines = f.read().split('\n')
		code = convert(*lines).split('\n')
		self.assertEqual(len(code), len(lines))
		for before, after in zip(lines, code):
			self.assertEqual(re.findall(r'\w+', before), re.findall(r'\w+', after))

	def test_errors(self):
		self.assertError('Indentation error', 2, 'x()', '\ty()')
		self.assertError('Indentation error', 3, 'void f ():', '\tif a:', '\t\t\tx()')
		self.assertError('line starts with space', 2, 'void f ():', ' x()')
		self.assertError('line starts with space', 1, ' void f ():')
		self.assertError(": is missing after 'if'", 2, 'void f ():', '\tif a', '\t\tx()')
		self.assertError(": is missing after 'while'", 2, 'void f ():', '\twhile (a)')
		self.assertError(": is missing after 'else'", 1, 'else')
		self.assertError(": is missing after 'case'", 1, 'case 1')
		self.assertError(": is missing after 'for'", 1, 'for int a : b')
		self.assertError("nothing follows 'if'", 1, 'if :')
		self.assertError('a closing bracket', 2, 'x()', 'y(1', 'z()')

	def test_result_is_written_or_the_error_returned(self):
		class Buffer:
			get_start_iter = get_end_iter = lambda self: None
			get_text = lambda self, *args: self.text
		buffer_ = Buffer()
		buffer_.text = 'x()'
		self.assertIs(parser.create_arduino_file(buffer_, 'out.ino'), True)
		with open('out.ino') as f:
			self.assertEqual(f.read(), 'x();\n')
		buffer_.text = '\tx()'
		self.assertIn('on line 1.', parser.create_arduino_file(buffer_, 'out.ino'))

	def test_find_functions(self):
		self.assertEqual(parser.find_functions('\n'.join((
			'//TODO:', 'http://x.org', 'unsigned long f (int a): // b', '\tif g():', 'int h()', 'struct s:', 
			'enum class e : int:', 'A::A ():', 'public:', '/*', 'void no ():', '*/', 'ISR (TIMER1_OVF_vect):'))), 
			[('f', 2), ('s', 5), ('e', 6), ('A::A', 7), ('ISR', 12)])


if __name__ == '__main__':
	unittest.main()
