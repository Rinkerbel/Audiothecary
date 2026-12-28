"""What the uninstaller for Windows deletes has to be what the app downloads."""

import re
from pathlib import Path

from converter.audio import speech

SCRIPT = (Path(__file__).parents[1] / "packaging/windows/installer.nsi").read_text("utf-8")


def test_the_uninstaller_knows_every_model():
    names = {name for model in speech.MODELS + speech.FORMER for _, name in model.downloads}
    assert {f"ggml-{key}.bin" for key in re.findall(r'!insertmacro DeleteModel "(.+)"', SCRIPT)} == names


def test_the_uninstaller_knows_every_folder_with_a_program():
    cleared = re.findall(r'!insertmacro Clear "un\." "\$\{SPEECH\}\\(.+)"', SCRIPT)
    assert set(speech._FOLDERS.values()) <= set(cleared)
