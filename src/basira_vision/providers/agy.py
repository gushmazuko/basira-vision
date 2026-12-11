"""Provider that reads pages through the Antigravity CLI (``agy``) in headless mode.

Instead of an HTTP request, every page is one ``agy -p`` run: the page image (and its strips)
are put into an empty temporary folder, the CLI is started there with the prompt and the file
names, and the text comes back in the ``response`` field of its JSON output. The CLI uses the
account the user signed in with (``agy login``); no API key is involved.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..utils.errors import (
    AuthenticationError,
    EndpointUnreachableError,
    RateLimitError,
    UnfinishedReplyError,
    VisionProviderError,
    handle_provider_error,
)
from ..utils.logging import get_logger
from .base import VisionProvider
from .gemini import MARKERS_NOTE, SENTENCE_MARKER, STRIPS_NOTE, strip_markers

logger = get_logger("providers.agy")

EXECUTABLE = "agy"
_PRINT_TIMEOUT_S = 600  # the CLI's own limit for one run
_KILL_AFTER_S = _PRINT_TIMEOUT_S + 30  # ours, in case the CLI does not keep its limit
_CHECK_TIMEOUT_S = 30
_COPIED_AS_IS = (".png", ".jpg", ".jpeg")  # other page formats are converted to PNG

# The CLI is an agent: it answers a page without text, or a file it cannot open, in its own
# words, and those words would be written into the book as the page. Fixed replies for these
# cases let them be told apart from a transcription.
BLANK_REPLY = "[blank page]"
UNREADABLE_REPLY = "[cannot read]"
_FILES_NOTE = (
    "\n\nFILES:\n"
    "- {files}\n"
    "\nREPLY:\n"
    "- Reply with the transcription only: no introduction, no comments, no links to files.\n"
    f"- If the page holds no text at all, reply with exactly {BLANK_REPLY}\n"
    f"- If you cannot open an image file, reply with exactly {UNREADABLE_REPLY} and the reason."
)
_TEXT_NOTE = "\n\nREPLY:\n- Reply with the requested text only: no introduction and no comments."

_AUTH_ERROR = re.compile(r"sign(ed)? in|log ?in|unauthenticated|credential|permission|suspended|disabled|\b40[13]\b",
                         re.I)
_LIMIT_ERROR = re.compile(r"quota|rate limit|limit (reached|exceeded)|exhausted|\b429\b", re.I)
# The CLI also finds a conversation by the start of its ID, so only a whole ID is ever given to it.
_CONVERSATION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def _last_json_object(output: str) -> Optional[Dict[str, Any]]:
    """The JSON object the CLI printed; it may come after lines of other text."""
    for line in reversed(output.strip().splitlines()):
        if line.lstrip().startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict):
                return data
    return None


def _first_line(text: str, limit: int = 160) -> str:
    line = (text.strip().splitlines() or [""])[0].strip()
    return f"{line[:limit]}…" if len(line) > limit else line


class AgyProvider(VisionProvider):
    """Reads pages and generates text by running the Antigravity CLI once per request."""

    def __init__(self, model_name: str, executable: str = EXECUTABLE):
        super().__init__(f"Antigravity CLI ({model_name})")
        self.model_name = model_name
        self.executable = executable
        self.endpoint = "agy"
        self._warned_about_history = False

    def _forget(self, conversation_id: Any) -> None:
        """Remove the conversation a run left in the CLI's history: a book would leave one per page.

        Only the conversation of our own run, named by its whole ID, and never with a filter.
        A removal that fails costs nothing but the entry, so the page is not failed for it.
        """
        if not isinstance(conversation_id, str) or not _CONVERSATION_ID.fullmatch(conversation_id):
            return
        try:
            done = subprocess.run([self.executable, "conversations", "clean", "--yes", conversation_id],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=_CHECK_TIMEOUT_S)
            problem = None if done.returncode == 0 else _first_line(done.stderr or done.stdout) or "no reason given"
        except (OSError, subprocess.TimeoutExpired) as e:
            problem = type(e).__name__
        if problem is None:
            logger.debug(f"removed the {self.executable} conversation {conversation_id}")
            return
        message = f"could not remove the conversation {conversation_id} from the {self.executable} history: {problem}"
        if self._warned_about_history:
            logger.info(message)
        else:
            self._warned_about_history = True
            logger.warning(f"{message} (said once; every page leaves one conversation there)")

    def _run(self, prompt: str, folder: Path, what: str, thinking_level: Optional[str] = None) -> str:
        """Run the CLI once in ``folder`` and return its reply, or raise what went wrong."""
        command = [self.executable, "--print", prompt, "--model", self.model_name, "--output-format", "json",
                   "--sandbox", "--disable-slash-commands", "--print-timeout", f"{_PRINT_TIMEOUT_S}s"]
        if thinking_level:
            command += ["--effort", thinking_level.lower()]
        # A Ctrl-C in the terminal must not reach the CLI: the first one lets the page finish.
        own_group: Dict[str, Any] = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
            else {"start_new_session": True})
        try:
            process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                       **own_group)
        except OSError as e:
            raise VisionProviderError(f"cannot start {self.executable}: {e.strerror or e}") from None
        try:
            output, errors = process.communicate(timeout=_KILL_AFTER_S)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise VisionProviderError(f"{self.executable} did not answer in {_KILL_AFTER_S} s") from None
        except BaseException:  # a second Ctrl-C: the page is given up, and so is its run
            process.kill()
            raise

        data = _last_json_object(output)
        if data is None:
            detail = _first_line(errors) or _first_line(output) or f"exit code {process.returncode}"
            raise VisionProviderError(f"{self.executable} gave no result: {detail}")
        self._forget(data.get("conversation_id"))
        usage = data.get("usage") or {}
        if usage:
            logger.info(f"usage {what}: prompt={usage.get('input_tokens')} thoughts={usage.get('thinking_tokens')} "
                        f"output={usage.get('output_tokens')}")
        status = str(data.get("status") or "").upper()
        if status != "SUCCESS":
            detail = _first_line(str(data.get("error") or "")) or _first_line(errors) or status or "no status"
            if _LIMIT_ERROR.search(detail):
                raise RateLimitError(f"{self.executable}: {detail}")
            if _AUTH_ERROR.search(detail):
                raise AuthenticationError(f"{self.executable}: {detail}")
            raise VisionProviderError(f"{self.executable}: {detail}")
        return str(data.get("response") or "").strip()

    @handle_provider_error
    def extract_text(self, image_path: Path, prompt: str, strips: int = 0,
                     media_resolution: Optional[str] = None, thinking_level: Optional[str] = None,
                     sentence_markers: bool = False) -> str:
        """Read the text on a page image, optionally with full-resolution strips of it."""
        if media_resolution:
            raise VisionProviderError("the media resolution cannot be set with the agy backend")
        with tempfile.TemporaryDirectory(prefix="basira_agy_") as tmp:
            folder = Path(tmp)
            suffix = image_path.suffix.lower()
            page = folder / f"page{suffix if suffix in _COPIED_AS_IS else '.png'}"
            if suffix in _COPIED_AS_IS:
                shutil.copyfile(image_path, page)
            else:
                self.load_image(image_path).save(page)
            names: List[str] = [page.name]
            if strips > 0:
                for number, strip in enumerate(self.split_strips(self.load_image(image_path), strips), start=1):
                    strip.save(folder / f"strip_{number}.png")
                    names.append(f"strip_{number}.png")
                prompt += STRIPS_NOTE.format(count=strips)
                files = ("The images are files in the current directory, in this order: "
                         f"{', '.join(names)}. Open all of them.")
            else:
                files = f"The page is the image file {page.name} in the current directory. Open it and transcribe it."
            if sentence_markers:
                prompt += MARKERS_NOTE.format(marker=SENTENCE_MARKER)
            prompt += _FILES_NOTE.format(files=files)
            text = self._run(prompt, folder, image_path.name, thinking_level)

        if text.lower().startswith(UNREADABLE_REPLY):
            reason = text[len(UNREADABLE_REPLY):].strip(" :.-") or "no reason given"
            raise VisionProviderError(f"{self.executable} could not open the page image: {_first_line(reason)}")
        if not text:
            raise UnfinishedReplyError("empty reply")
        if text.lower() == BLANK_REPLY:
            return ""
        if sentence_markers:
            text, found = strip_markers(text)
            logger.info(f"sentence markers {image_path.name}: {found} removed")
        return text

    @handle_provider_error
    def generate_text(self, prompt: str) -> str:
        """Send a text-only prompt."""
        logger.debug(f"Prompt: {len(prompt)} chars")  # not its text: the page is in it, and logs are kept
        with tempfile.TemporaryDirectory(prefix="basira_agy_") as tmp:
            text = self._run(prompt + _TEXT_NOTE, Path(tmp), "text")
        if not text:
            raise UnfinishedReplyError("empty reply")
        return text

    def check_connection(self) -> Optional[str]:
        """
        Check that the CLI is installed and signed in before a run starts.

        Returns:
            None when it is ready, or a warning when the sign-in could not be checked

        Raises:
            EndpointUnreachableError: The CLI is not installed
            AuthenticationError: The CLI is not signed in
        """
        if shutil.which(self.executable) is None:
            raise EndpointUnreachableError(f"{self.executable} was not found on this computer")
        try:
            status = subprocess.run([self.executable, "login", "--status"], stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=_CHECK_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"could not check the {self.executable} sign-in ({type(e).__name__}); trying anyway"
        if status.returncode != 0:
            raise AuthenticationError(f"{self.executable} is not signed in")
        return None
