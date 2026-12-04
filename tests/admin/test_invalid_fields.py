"""A field the browser finds not valid as a form is sent is red, everywhere, until it is valid (1.0.194): These addresses
only's list left empty said Fill in this field with no red border"""
from pathlib import Path
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


class InvalidFieldTests(unittest.TestCase):
	def test_every_invalid_field_is_red_until_valid(self):
		text = APP_JS.read_text()
		self.assertIn('document.addEventListener("invalid", (event) => {', text)
		start = text.index('document.addEventListener("invalid"')
		block = text[start:text.index("function clearFieldErrors(", start)]
		# Caught on the way down: invalid does not bubble
		self.assertIn('field.classList.add("field-missing");\n\tfield.setAttribute("aria-invalid", "true");\n}, true);', block)
		self.assertIn('for (const kind of ["input", "change"])', block)
		self.assertIn("if (!field?.validity?.valid || field.dataset?.blocked !== undefined) return;", block)
		# A radio's whole group once one is chosen
		self.assertIn('field.type === "radio" && field.name', block)


if __name__ == "__main__":
	unittest.main()
