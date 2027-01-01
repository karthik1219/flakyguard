import pytest

from flakyguard.cli import main


def test_directory_result_cannot_be_used_as_history(tmp_path, capsys):
    result = tmp_path / "sample-result.json"
    original = b'{"name": "sample", "status": "passed"}'
    result.write_bytes(original)
    with pytest.raises(SystemExit) as error:
        main([str(tmp_path), "--history", str(result)])
    assert error.value.code == 2
    assert "--history" in capsys.readouterr().err
    assert result.read_bytes() == original
