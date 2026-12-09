from pathlib import Path

import pytest

from app import modelswap
from app.books import BookError


def test_writing_catalog_has_three_models():
    ids = [item["id"] for item in modelswap.writing_model_specs()]
    assert ids == ["qwen3", "qwen4", "glm"]
    qwen4 = modelswap.resolve_writing_model("qwen4")
    assert qwen4["path"].endswith("Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf")


def test_resolve_writing_model_unknown():
    with pytest.raises(BookError):
        modelswap.resolve_writing_model("nope")


def test_model_id_from_command_line():
    assert modelswap.model_id_from_command_line(
        r"llama-server.exe -m C:\LLM\Qwen3.8-27B-GGUF\Qwen3.8-27B-UD-Q5_K_M.gguf -c 65536"
    ) == "qwen3"
    assert modelswap.model_id_from_command_line(
        r"... Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf --jinja"
    ) == "qwen4"
    assert modelswap.model_id_from_command_line(
        r"... GLM-4.7-Flash-UD-Q4_K_XL.gguf"
    ) == "glm"
    assert modelswap.model_id_from_command_line("") is None


def test_llama_server_args_include_jinja_and_context(monkeypatch, tmp_path):
    monkeypatch.setattr(modelswap, "WRITING_MODEL_STATE_PATH", tmp_path / "writing_model.json")
    monkeypatch.delenv("NOVEL_WRITER_LLAMA_MODEL", raising=False)
    args = modelswap.llama_server_args(model_id="qwen4")
    assert "-c" in args
    assert "65536" in args
    assert "--jinja" in args
    assert "-ngl" in args
    assert args[args.index("-m") + 1].endswith("Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf")


def test_save_and_read_selected_writing_model(tmp_path, monkeypatch):
    monkeypatch.setattr(modelswap, "WRITING_MODEL_STATE_PATH", tmp_path / "writing_model.json")
    modelswap.save_selected_writing_model("glm")
    assert modelswap.selected_writing_model_id() == "glm"
