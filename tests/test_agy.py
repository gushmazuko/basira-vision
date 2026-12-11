import json
import subprocess

import pytest
from PIL import Image

from basira_vision import cli
from basira_vision.providers import agy, create_provider
from basira_vision.providers.agy import BLANK_REPLY, UNREADABLE_REPLY, AgyProvider
from basira_vision.providers.gemini import GeminiProvider
from basira_vision.utils.errors import (
    AuthenticationError,
    EndpointUnreachableError,
    RateLimitError,
    UnfinishedReplyError,
    VisionProviderError,
)
from basira_vision.utils.pages import read_page_document
from test_cli import ocr_output, run


def result(response="", status="SUCCESS", **more):
    return json.dumps({"conversation_id": "c1", "status": status, "response": response, **more})


class FakeCLI:
    """Stands in for the agy program: records every run and answers from a script."""

    def __init__(self, monkeypatch, *outputs, errors="", code=0, hang=False):
        self.outputs, self.errors, self.code, self.hang = list(outputs), errors, code, hang
        self.runs = []  # (command, files in the folder, options)
        self.killed = 0
        fake = self

        class Process:
            returncode = code

            def __init__(self, command, cwd=None, **options):
                fake.runs.append((command, sorted(p.name for p in cwd.iterdir()), {"cwd": cwd, **options}))

            def communicate(self, timeout=None):
                if fake.hang and not fake.killed:
                    raise subprocess.TimeoutExpired("agy", timeout)
                return (fake.outputs.pop(0) if fake.outputs else ""), fake.errors

            def kill(self):
                fake.killed += 1

        monkeypatch.setattr(agy.subprocess, "Popen", Process)

    @property
    def command(self):
        return self.runs[-1][0]

    @property
    def prompt(self):
        return self.command[self.command.index("--print") + 1]

    def option(self, name):
        return self.command[self.command.index(name) + 1]


@pytest.fixture
def page(tmp_path):
    path = tmp_path / "page_007.png"
    Image.new("RGB", (40, 90), "white").save(path)
    return path


def test_a_page_is_read_by_one_run_of_the_cli_in_a_folder_of_its_own(monkeypatch, page):
    fake = FakeCLI(monkeypatch, result(" text of the page \n"))
    assert AgyProvider("model-x").extract_text(page, "read") == "text of the page"

    [(command, files, options)] = fake.runs
    assert command[0] == "agy" and fake.option("--model") == "model-x" and fake.option("--output-format") == "json"
    assert "--sandbox" in command and "--disable-slash-commands" in command and "--effort" not in command
    assert files == ["page.png"]
    assert not options["cwd"].exists()  # the folder is removed after the run
    assert options["cwd"] != page.parent  # the other pages of the book are not next to it
    assert fake.prompt.startswith("read") and "image file page.png in the current directory" in fake.prompt
    assert BLANK_REPLY in fake.prompt and UNREADABLE_REPLY in fake.prompt


def test_strips_are_given_as_files_in_reading_order(monkeypatch, page):
    fake = FakeCLI(monkeypatch, result("text"))
    AgyProvider("m").extract_text(page, "read", strips=3)
    assert fake.runs[0][1] == ["page.png", "strip_1.png", "strip_2.png", "strip_3.png"]
    assert "in this order: page.png, strip_1.png, strip_2.png, strip_3.png" in fake.prompt
    assert fake.prompt.index("IMAGES:") < fake.prompt.index("FILES:")


def test_the_thinking_level_is_passed_as_the_effort(monkeypatch, page):
    fake = FakeCLI(monkeypatch, result("text"))
    AgyProvider("m").extract_text(page, "read", thinking_level="HIGH")
    assert fake.option("--effort") == "high"


def test_a_photo_keeps_its_format_and_other_formats_become_png(monkeypatch, tmp_path):
    photo, scan = tmp_path / "page_001.jpg", tmp_path / "page_002.tiff"
    Image.new("RGB", (40, 90), "white").save(photo)
    Image.new("RGB", (40, 90), "white").save(scan)
    fake = FakeCLI(monkeypatch, result("one"), result("two"))
    AgyProvider("m").extract_text(photo, "read")
    AgyProvider("m").extract_text(scan, "read")
    assert [files for _, files, _ in fake.runs] == [["page.jpg"], ["page.png"]]


def test_a_page_without_text_is_a_blank_page_and_not_the_words_of_the_cli(monkeypatch, page):
    FakeCLI(monkeypatch, result("[Blank Page]\n"))
    assert AgyProvider("m").extract_text(page, "read") == ""


def test_an_image_the_cli_cannot_open_fails_the_page(monkeypatch, page):
    FakeCLI(monkeypatch, result("[cannot read] page.png does not exist in the current directory."))
    with pytest.raises(VisionProviderError, match="could not open the page image: page.png does not exist"):
        AgyProvider("m").extract_text(page, "read")


def test_an_empty_reply_is_an_unfinished_page(monkeypatch, page):
    FakeCLI(monkeypatch, result(""))
    with pytest.raises(UnfinishedReplyError, match="empty reply"):
        AgyProvider("m").extract_text(page, "read")


def test_sentence_markers_are_asked_for_and_removed(monkeypatch, page):
    fake = FakeCLI(monkeypatch, result("One. [sentence] Two. [sentence]"))
    assert AgyProvider("m").extract_text(page, "read", sentence_markers=True) == "One. Two."
    assert fake.prompt.index("SENTENCE MARKERS:") < fake.prompt.index("FILES:")


def test_the_media_resolution_cannot_be_set(monkeypatch, page):
    fake = FakeCLI(monkeypatch, result("text"))
    with pytest.raises(VisionProviderError, match="media resolution"):
        AgyProvider("m").extract_text(page, "read", media_resolution="high")
    assert fake.runs == []


@pytest.mark.parametrize(
    ("error", "kind", "shown"),
    [
        ('invalid model selection (--model "x"): model x is not recognized\nAvailable models:\n  A',
         VisionProviderError, "agy: invalid model selection"),
        ("You have reached your quota for Gemini models", RateLimitError, "quota"),
        ("You are not signed in. Run agy login", AuthenticationError, "not signed in"),
    ],
)
def test_an_error_of_the_cli_fails_the_page_with_its_first_line(monkeypatch, page, error, kind, shown):
    FakeCLI(monkeypatch, "some text printed first\n" + result(status="ERROR", error=error), code=1)
    with pytest.raises(kind, match=shown) as raised:
        AgyProvider("m").extract_text(page, "read")
    assert "Available models" not in str(raised.value)
    if kind is VisionProviderError:
        assert type(raised.value) is VisionProviderError  # it does not stop the run like a rejected sign-in


def test_output_that_is_not_a_result_fails_the_page(monkeypatch, page):
    FakeCLI(monkeypatch, "panic: something broke\n", errors="fatal: no network\nmore", code=2)
    with pytest.raises(VisionProviderError, match="agy gave no result: fatal: no network"):
        AgyProvider("m").extract_text(page, "read")


def test_a_run_that_never_ends_is_killed(monkeypatch, page):
    fake = FakeCLI(monkeypatch, hang=True)
    with pytest.raises(VisionProviderError, match="did not answer"):
        AgyProvider("m").extract_text(page, "read")
    assert fake.killed == 1


def test_the_cli_runs_apart_from_the_terminal_so_ctrl_c_lets_the_page_finish(monkeypatch, page):
    fake = FakeCLI(monkeypatch, result("text"))
    AgyProvider("m").extract_text(page, "read")
    options = fake.runs[0][2]
    assert options.get("start_new_session") or options.get("creationflags")
    assert options["stdin"] == subprocess.DEVNULL


def test_a_missing_program_fails_the_page(monkeypatch, page):
    def missing(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(agy.subprocess, "Popen", missing)
    with pytest.raises(VisionProviderError, match="cannot start agy"):
        AgyProvider("m").extract_text(page, "read")


def test_text_is_generated_without_files_and_never_empty(monkeypatch):
    fake = FakeCLI(monkeypatch, result("translated\n"), result(""))
    provider = AgyProvider("m")
    assert provider.generate_text("Translate: the page") == "translated"
    assert fake.runs[0][1] == [] and fake.prompt.startswith("Translate: the page")
    assert "Reply with the requested text only" in fake.prompt
    with pytest.raises(UnfinishedReplyError, match="empty reply"):
        provider.generate_text("Translate: the page")


def test_token_usage_is_logged(monkeypatch, page, caplog):
    usage = {"input_tokens": 1200, "output_tokens": 450, "thinking_tokens": 30}
    FakeCLI(monkeypatch, result("text", usage=usage))
    with caplog.at_level("INFO", logger="basira_vision"):
        AgyProvider("m").extract_text(page, "read")
    assert f"usage {page.name}: prompt=1200 thoughts=30 output=450" in caplog.text


CONVERSATION = "e1a4fce1-896b-4f94-a2d6-c38418b804b1"


def cleanups(monkeypatch, code=0, errors=""):
    calls = []

    def fake_run(command, **options):
        calls.append(command)
        return subprocess.CompletedProcess(command, code, "", errors)

    monkeypatch.setattr(agy.subprocess, "run", fake_run)
    return calls


def test_the_conversation_of_a_run_is_removed_from_the_history_of_the_cli(monkeypatch, page):
    calls = cleanups(monkeypatch)
    FakeCLI(monkeypatch, result("text", conversation_id=CONVERSATION), result("tr", conversation_id=CONVERSATION))
    provider = AgyProvider("m")
    assert provider.extract_text(page, "read") == "text"
    assert provider.generate_text("translate") == "tr"
    assert calls == [["agy", "conversations", "clean", "--yes", CONVERSATION]] * 2


def test_a_failed_run_is_removed_from_the_history_too(monkeypatch, page):
    calls = cleanups(monkeypatch)
    FakeCLI(monkeypatch, result(status="ERROR", error="model overloaded", conversation_id=CONVERSATION), code=1)
    with pytest.raises(VisionProviderError, match="model overloaded"):
        AgyProvider("m").extract_text(page, "read")
    assert calls == [["agy", "conversations", "clean", "--yes", CONVERSATION]]


@pytest.mark.parametrize("conversation_id", ["", "e1a4", CONVERSATION[:-1], CONVERSATION + "0", f" {CONVERSATION}",
                                             "--older-than", None, 7, [CONVERSATION]])
def test_only_a_whole_conversation_id_is_ever_removed(monkeypatch, page, conversation_id):
    calls = cleanups(monkeypatch)
    FakeCLI(monkeypatch, result("text", conversation_id=conversation_id))
    assert AgyProvider("m").extract_text(page, "read") == "text"
    assert calls == []


def test_a_removal_that_fails_does_not_fail_the_page_and_is_said_once(monkeypatch, page, caplog):
    cleanups(monkeypatch, code=1, errors='Error: conversation "x" not found\n')
    FakeCLI(monkeypatch, result("one", conversation_id=CONVERSATION), result("two", conversation_id=CONVERSATION))
    provider = AgyProvider("m")
    with caplog.at_level("INFO", logger="basira_vision"):
        assert provider.extract_text(page, "read") == "one"
        assert provider.extract_text(page, "read") == "two"
    levels = [r.levelname for r in caplog.records if "could not remove the conversation" in r.getMessage()]
    assert levels == ["WARNING", "INFO"]

    def broken(command, **options):
        raise subprocess.TimeoutExpired(command, 30)

    monkeypatch.setattr(agy.subprocess, "run", broken)
    FakeCLI(monkeypatch, result("three", conversation_id=CONVERSATION))
    assert provider.extract_text(page, "read") == "three"


def test_the_check_before_a_run(monkeypatch):
    provider = AgyProvider("m")
    monkeypatch.setattr(agy.shutil, "which", lambda name: None)
    with pytest.raises(EndpointUnreachableError, match="agy was not found"):
        provider.check_connection()

    monkeypatch.setattr(agy.shutil, "which", lambda name: "/bin/agy")
    codes = iter([1, 0])
    monkeypatch.setattr(agy.subprocess, "run",
                        lambda *args, **kwargs: subprocess.CompletedProcess(args, next(codes), "", ""))
    with pytest.raises(AuthenticationError, match="not signed in"):
        provider.check_connection()
    assert provider.check_connection() is None

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("agy", 30)

    monkeypatch.setattr(agy.subprocess, "run", slow)
    assert "trying anyway" in provider.check_connection()


def test_the_backend_chooses_the_provider():
    assert isinstance(create_provider(api_key=None, model_name="m", backend="agy"), AgyProvider)
    assert isinstance(create_provider(api_key="k", model_name="m"), GeminiProvider)


# ---------------------------------------------------------------------------- commands


def test_ocr_reads_through_the_cli_without_an_api_key(provider, make_pdf, tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    result = run("ocr", make_pdf(2), "--backend", "agy")
    assert result.exit_code == 0, result.output
    assert provider.backends == ["agy"]
    assert "gemini-4-hydrogen via agy" in result.stderr.splitlines()[0]
    meta, _ = read_page_document(ocr_output(tmp_path).read_text())
    assert meta["ai_provider"] == "Antigravity CLI"


def test_the_default_backend_is_the_api_and_needs_its_key(provider, make_pdf, tmp_path, monkeypatch):
    assert run("ocr", make_pdf(1)).exit_code == 0
    assert provider.backends == ["gemini"]
    assert read_page_document(ocr_output(tmp_path).read_text())[0]["ai_provider"] == "Gemini"
    monkeypatch.delenv("GEMINI_API_KEY")
    result = run("ocr", make_pdf(1), "--overwrite")
    assert result.exit_code == 1 and "GEMINI_API_KEY is not set" in result.stderr


def test_the_environment_chooses_the_backend_and_the_option_wins(provider, make_pdf, monkeypatch):
    monkeypatch.setenv("BASIRA_BACKEND", "agy")
    pdf = make_pdf(1)
    assert run("ocr", pdf).exit_code == 0
    assert run("ocr", pdf, "--overwrite", "--backend", "gemini").exit_code == 0
    assert provider.backends == ["agy", "gemini"]

    monkeypatch.setenv("BASIRA_BACKEND", "openai")
    result = run("ocr", pdf, "--overwrite")
    assert result.exit_code == 1 and "BASIRA_BACKEND must be one of gemini, agy" in result.stderr


def test_a_book_is_continued_through_another_backend_and_the_suggested_commands_keep_it(provider, make_pdf, tmp_path):
    pdf = make_pdf(3)
    provider.fail_pages = {2, 3}
    assert run("ocr", pdf).exit_code == 3

    provider.fail_pages = {3}
    result = run("ocr", pdf, "--resume", "--backend", "agy")
    assert result.exit_code == 3, result.output
    assert provider.backends == ["gemini", "agy"]
    assert "basira ocr book.pdf --backend agy --resume" in result.stderr
    meta, _ = read_page_document(ocr_output(tmp_path).read_text())
    assert meta["ai_provider"] == "Gemini"  # the file keeps what it was started with


def test_the_media_resolution_is_refused_with_the_cli_backend(provider, make_pdf, tmp_path):
    result = run("ocr", make_pdf(1), "--backend", "agy", "--media-resolution", "high")
    assert result.exit_code == 1
    assert "--media-resolution cannot be used with the agy backend" in result.stderr
    assert provider.ocr_calls == [] and not ocr_output(tmp_path).exists()


def test_translate_goes_through_the_chosen_backend(provider, tmp_path):
    source = tmp_path / "book.md"
    source.write_text('---\nsource_language: "english"\n---\n\n<!-- Page 1 -->\none\n')
    result = run("translate", source, "--custom-prompt", "CTX[{context_section}] SRC[{text}]", "--backend", "agy")
    assert result.exit_code == 0, result.output
    assert provider.backends == ["agy"] and "via agy" in result.stderr


def test_a_cli_that_is_not_installed_or_not_signed_in_stops_before_any_page(make_pdf, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(cli, "create_provider", lambda **kwargs: AgyProvider(kwargs["model_name"], "agy-not-here"))
    result = run("ocr", make_pdf(1), "--backend", "agy")
    assert result.exit_code == 1
    assert "cannot use the agy backend: agy-not-here was not found on this computer" in result.stderr

    monkeypatch.setattr(agy.shutil, "which", lambda name: "/bin/agy")
    monkeypatch.setattr(agy.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 1, "", ""))
    result = run("ocr", make_pdf(1), "--backend", "agy")
    assert result.exit_code == 1 and "is not signed in" in result.stderr and "agy login" in result.stderr
    assert not ocr_output(tmp_path).exists()
