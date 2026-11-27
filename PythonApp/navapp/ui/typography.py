"""One bundled proportional font for labels, controls and editable text."""
from pathlib import Path
from kivy import kivy_data_dir
from kivy.core.text import LabelBase
from kivy.lang import Builder

FONT = 'NavAppSans'
_fonts = Path(kivy_data_dir) / 'fonts'
LabelBase.register(name=FONT,
                   fn_regular=str(_fonts / 'Roboto-Regular.ttf'),
                   fn_bold=str(_fonts / 'Roboto-Bold.ttf'),
                   fn_italic=str(_fonts / 'Roboto-Italic.ttf'),
                   fn_bolditalic=str(_fonts / 'Roboto-BoldItalic.ttf'))
Builder.load_string("""
<Label>:
    font_name: 'NavAppSans'
<TextInput>:
    font_name: 'NavAppSans'
""")
