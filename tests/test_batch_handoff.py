"""Offline subprocess contract checks for the batch command."""

from pathlib import Path

import pytest

import run_batches


@pytest.mark.parametrize(
    ("merge_ok", "receipt_ok", "qa_ok"),
    [(False, False, False), (True, False, False), (True, True, False), (True, True, True)],
)
def test_batch_handoff(tmp_path, monkeypatch, merge_ok, receipt_ok, qa_ok):
    monkeypatch.chdir(tmp_path)
    combined = tmp_path / "this run.json"
    combined.write_text("[{}]", encoding="utf-8")
    calls = []

    def fake_step(cmd, label):
        calls.append(cmd[1])
        if cmd[1] == "merge_outputs.py":
            if receipt_ok:
                Path(cmd[cmd.index("--result-path-file") + 1]).write_text(
                    str(combined), encoding="utf-8"
                )
            return merge_ok
        assert cmd[2:] == ["--file", str(combined), "--require-pass"]
        return qa_ok

    monkeypatch.setattr(run_batches, "_run_subprocess", fake_step)
    if qa_ok:
        run_batches._merge_and_audit()
    else:
        with pytest.raises(SystemExit) as exc:
            run_batches._merge_and_audit()
        assert exc.value.code not in (None, 0)
    expected = ["merge_outputs.py"]
    if merge_ok and receipt_ok:
        expected.append("qa_audit.py")
    assert calls == expected
