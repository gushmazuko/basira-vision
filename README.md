<h3 align="center">
  <img src="https://raw.githubusercontent.com/gushmazuko/basira-vision/main/assets/basira-vision-wordmark.png" alt="Basira Vision" width="360"><br>
  Scanned book in, a new edition in your language out
</h3>

<p align="center">
  <a href="https://github.com/gushmazuko/basira-vision/actions/workflows/ci.yml"><img src="https://github.com/gushmazuko/basira-vision/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-34A853" alt="MIT License"></a>
</p>

Basira Vision is a command-line tool that turns a scanned book into a typeset
PDF in another language. A vision model reads every page image, the text is
translated page by page with the previous page as context, and Pandoc + Typst
lay it out as a book. Between the steps you get plain markdown files to
review and fix.

<p align="center">
  <img src="https://raw.githubusercontent.com/gushmazuko/basira-vision/main/assets/before-after.png" alt="Left: a skewed, noisy scanned page of Alice's Adventures in Wonderland with no text layer. Right: the same page as a typeset Russian edition produced by Basira Vision." width="100%">
</p>

## How it works

<p align="center">
  <img src="https://raw.githubusercontent.com/gushmazuko/basira-vision/main/assets/pipeline.svg" alt="Pipeline: scanned PDF → ocr (vision model) → markdown with page markers → translate (sliding-window context) → translated markdown → typst (pandoc + typst) → book PDF" width="100%">
</p>

1. **`basira ocr`** renders each page to an image and has a vision model
   read it. This works where classic OCR struggles: no text layer, skewed or
   noisy scans, complex scripts, diacritics, less common languages.
   Per-language prompts handle details such as reading direction or letters
   models tend to confuse.
2. **`basira translate`** translates one page at a time with a one-page
   **sliding window**: the finished translation of the previous page goes
   along as context, so each page is translated as a continuation of the
   text, not as an isolated fragment. A failed page clears the window, so
   one bad page never affects the next.
3. **`basira typst`** typesets the result as an A5 book: title page,
   optional translator's preface, table of contents, running heads,
   footnotes, and an even page count for printing. Everything comes from
   one editable Typst template.

Every stage saves after each page and can resume where it stopped.

## Install

You need Python 3.10+, [Pandoc](https://pandoc.org/installing.html) and
[Typst](https://github.com/typst/typst#installation) (Pandoc and Typst are
only used by the `typst` step).

```bash
# macOS
brew install pandoc typst
# Debian/Ubuntu (Typst from its releases page or `cargo install typst-cli`)
sudo apt install pandoc
# Windows
winget install JohnMacFarlane.Pandoc Typst.Typst
```

The book is set in [PT Serif](https://fonts.google.com/specimen/PT+Serif).
It comes with macOS; on Linux and Windows download it from Google Fonts.

Then install the CLI with [uv](https://docs.astral.sh/uv/) or pipx:

```bash
uv tool install basira-vision        # or: pipx install basira-vision
# latest development version:
uv tool install git+https://github.com/gushmazuko/basira-vision
```

## Quick start

Get an API key from [Google AI Studio](https://aistudio.google.com/) and
export it, or put it in a `.env` file in the directory you run from:

```bash
export GEMINI_API_KEY=your_key
```

```bash
# 1. OCR: writes workspace/mybook/mybook.md
basira ocr mybook.pdf --source-language english

# review and fix workspace/mybook/mybook.md, then

# 2. Translate: writes workspace/mybook/mybook_russian.md
basira translate workspace/mybook/mybook.md --target-language russian

# review the translation, then

# 3. Typeset: writes workspace/mybook/mybook_russian.pdf
basira typst workspace/mybook/mybook_russian.md --title "Title" --author "Author"
```

Title and author can also go into the YAML frontmatter at the top of the
markdown file, so plain `basira typst book.md` is enough.

For a long book, work in chunks or stop at any time. `--resume` keeps the
finished pages and processes only the missing or failed ones:

```bash
basira ocr mybook.pdf --page-range 1-100
basira ocr mybook.pdf --page-range 101-200 --resume
basira ocr mybook.pdf --resume              # retry pages that failed
```

Nothing you have is ever replaced silently: running a command again when
its output already exists stops and asks for `--resume` (keep it, including
your edits) or `--overwrite` (replace it on purpose). `--overwrite` deletes
the output and starts over; with `--page-range` it replaces only those pages
and leaves the rest of the file, and its settings, alone:

```bash
basira ocr mybook.pdf --page-range 7-9 --overwrite   # read pages 7-9 again
```

Options typed together with `--page-range … --overwrite` apply to those
pages only, so a single page can be read again in another way, for example
with another prompt when the model refuses it:

```bash
basira ocr mybook.pdf --page-range 100 --overwrite --custom-prompt other-prompt.txt
```

The run says which settings differ from the file. The frontmatter keeps the
file's own settings, and `--resume` keeps using them. If the file was made
with a custom prompt, `--custom-prompt ""` reads the pages with the language
prompt instead.

A page the model did not finish (blocked, for example RECITATION, or cut off
at the token limit) is recorded as failed with the reason, so `--resume`
retries it. A page the model finished with no text at all is kept as a
blank page.

Gemini stops a reply that repeats a known text word for word, with the
reason RECITATION, and a faithful transcription of a published book can be
exactly that. Such a page usually stops again when it is retried.
`--sentence-markers` is there to get it through: the model is asked to
write a marker after every sentence, so the reply no longer matches the
known text, and basira removes the markers before it writes the page:

```bash
basira ocr mybook.pdf --resume --sentence-markers   # retry the failed pages with markers
```

The option belongs to one run and is not recorded in the file, so it can be
added to a `--resume` and has to be typed again on the next run. Use it
only where pages are stopped: the model writes more, and the accuracy
figures below were measured without it.

`--resume` continues the same job. The settings that shape the text
(language, model, prompt, `--strips`, `--dpi` and the other OCR options)
are recorded in the file's frontmatter, and `--resume` reuses them, so the
retried pages are read exactly like the others. An option typed with a
different value stops the run instead of mixing two configurations in one
file, and `--resume` never starts a new file. For `translate`, give the
same `--target-language`: the output file is named after it.

## From paper, with a phone

No scanner and no PDF? `basira capture` makes a phone the input: you
photograph the pages, and each one is read as soon as it arrives.

```bash
basira capture mybook --source-language english --strips 3
```

1. The command prints a QR code and an address. Scan the code with the
   camera of a phone that is on the same network as the computer, or type
   the address into its browser.
2. Tap **Take a page**. The phone's own camera opens; one photo is one page.
3. Keep shooting, there is no need to wait: pages line up and are read one
   after another. The list shows every page with a thumbnail, its state and
   the first lines of its text.
4. Tap a page to open it: the photo, large enough to check the letters, and
   the whole text. **Retake** replaces the page with a new photo. A page
   that failed shows the reason and has its **Retake** button in the list.
5. Ctrl-C ends the session. The result is the same
   `workspace/mybook/mybook.md` that `ocr` writes, so `translate` and
   `typst` work on it unchanged.

Pages are numbered from 1. The **Next page** field holds the number the
next photo gets: set it to start a book at any page, or to go back and
insert a page you skipped. With the number of a page that is already there,
the button becomes **Retake page N**.

The terminal shows how many pages are read, waiting and failed, and a line
for every finished page with the beginning of its text.

To continue a book, run the same command again. It keeps the book's
settings, reads the photos that were not read yet and tries the failed
pages again. An option typed with another value than the book has stops the
command, as with `ocr --resume`. The photos stay in
`workspace/mybook/images/`.

Good to know:

- The photo goes to the model as it is, only turned upright. It is not
  cropped or straightened, so fill the frame with one page.
- A photo has to be a JPEG or a PNG; that is what a phone's camera normally
  gives a browser. Anything else is refused.
- The numbers in [Accuracy](#accuracy) were measured on scans, not on
  photos.
- Review and edit the markdown after the session, not while it runs: the
  running session writes the whole file after every page.
- The page is served over plain HTTP and is meant for your own network.
  The address contains a random key, new on every start, and only a device
  that was given the address can add pages. To use it from somewhere else,
  put it behind your own tunnel or VPN.

## What you see while it runs

<p align="center">
  <img src="https://raw.githubusercontent.com/gushmazuko/basira-vision/main/assets/terminal.svg" alt="basira ocr in a terminal: a header with input and output, a progress bar whose cells map the pages of the book, the page count, elapsed time and estimate, and a line saying the API is rate limiting with a countdown" width="100%">
</p>

- The progress bar is a map of the book: every cell is a page (or a slice
  of a long book), so you see *where* pages failed, not just how many.
  Pages finished in an earlier run are shown dimmer.
- Below it: what is happening right now, including retry countdowns and
  rate-limit waits; for `translate`, which page is used as context.
- Only failures are printed permanently, and repeated failures collapse into
  one line. If the endpoint goes down, the run stops after 5 failed pages in
  a row instead of failing the rest of the book.
- At the end: a summary with the exact command to retry, continue or run the
  next step.
- **Ctrl-C** once finishes the page in progress (its request is already
  sent) and pauses; press it again to stop at once. Either way nothing is
  lost: continue with `--resume`.

A page that fails is recorded with its reason in the marker and no text,
`<!-- Page 9 - Error: HTTP 500 INTERNAL -->`, so it never ends up in the
book. `--resume` retries it, or you can write the text under the marker
yourself: a page with text counts as done.

When the output is not a terminal (`nohup`, `| tee`, CI), each event becomes
one timestamped line, easy to `tail -f` and `grep`:

```
2026-10-27 20:44:31 ocr ok      page=5 progress=5/300 took=2.1s eta=9:58
2026-10-27 20:44:33 ocr retry   page=6 attempt=1/2 wait=1s reason="HTTP 500 INTERNAL"
```

`--log-format json` writes one JSON object per event instead. Progress and
messages go to stderr; stdout gets only the path of the result, so steps can
be chained: `basira translate "$(basira ocr book.pdf)" --target-language russian`.

Exit codes: `0` done, `3` done but some pages failed, `1` error or stopped,
`2` invalid usage, `130` paused with Ctrl-C.

### The log file

Whatever the terminal shows, every run is also written down next to the
file it produces, under the same name with `.log`:

```
workspace/mybook/mybook.md            mybook.log            ocr, capture
workspace/mybook/mybook_russian.md    mybook_russian.log    translate, typst
```

The log has the same timestamped lines as above, one run after another:
the command as it was typed and the version, the settings, every page,
retries, failures with their reasons, the tokens each request used, and the
summary. So after a long run or a session with the phone you can still see
what happened, and `grep failed mybook.log` finds the pages to look at.

```
2026-10-27 20:44:20 ocr run     basira=<version> pid=4242 command="basira ocr mybook.pdf --strips 3"
2026-10-27 20:44:20 ocr start   input=mybook.pdf output=workspace/mybook/mybook.md pages=300 todo=300 info="…"
2026-10-27 20:44:31 ocr ok      page=5 progress=5/300 took=2.1s eta=9:58
2026-10-27 20:44:33 ocr retry   page=6 attempt=1/2 wait=1s reason="HTTP 500 INTERNAL"
```

The text of the pages and the API key are never written to it. `--verbose`
adds the debug details to the log as well as to the terminal. A run that
fails before it has created anything leaves no log either, and
`--no-log` turns the log off.

## Why not just…

- **…use Tesseract or another classic OCR engine?** They need clean scans
  and good language data. A vision model copes much better with noise,
  skew, unusual fonts and complex scripts, and it outputs markdown with
  headings and lists instead of raw lines.
- **…use a PDF-to-markdown tool such as Marker or olmOCR?** They are good
  at extraction, but they stop at markdown. Basira Vision is about the
  whole edition: translation in which every page continues the one
  before, and typesetting.
- **…upload the PDF to a chatbot?** That works for a few pages. For a whole
  book you lose page structure, the thread of the text between sessions,
  the ability to resume, and a reviewable file between the steps.

## Accuracy

A hard case for OCR: scanned pages of a printed book in **Chechen**, a
low-resource language written in Cyrillic with the palochka (Ӏ), a letter
that looks like a plain vertical bar and that most engines misread. The
pages mix prose, a dictionary page, a captioned illustration and a table.

<p align="center">
  <img src="https://raw.githubusercontent.com/gushmazuko/basira-vision/main/assets/accuracy.svg" alt="Wrong words per 1,000 on 8 scanned pages of a printed Chechen book: EasyOCR 182.9, PaddleOCR 134.2, basira with gemini-4-hydrogen page only 3.9, basira with --strips 3 2.9. Lower is better." width="100%">
</p>

| Setup | Wrong words per 1,000 |
|---|---:|
| EasyOCR 1.7.2 (`che`) | 182.9 |
| PaddleOCR 3.7.0 (`che`) | 134.2 |
| basira, `gemini-4-hydrogen`, page only | 3.9 |
| basira, `gemini-4-hydrogen`, `--strips 3` | 2.9 |

Scored word by word against a transcription checked by a native speaker;
formatting is ignored, spelling counts. 2,444 words, 5 runs per basira
setup (the model does not give the same answer twice; the table shows the
mean). One book and one language: your scans will give other numbers.
Method, ranges and limits: [docs/benchmark.md](docs/benchmark.md).

## Local models and gateways

The client speaks the Gemini API protocol (`google-genai`). Set
`GEMINI_BASE_URL` to send every request to any server that implements the
same protocol instead of Google, for example a self-hosted gateway. A
gateway can front a hosted model or a local vision model (Gemma and the
like):

```bash
GEMINI_BASE_URL=http://gateway.local:8080   # service root, no /v1 suffix
GEMINI_MODEL=my-vision-model                # a model name the gateway serves
GEMINI_API_KEY=placeholder                  # whatever the gateway expects
```

The gateway has to implement the native Gemini endpoint
`POST /v1beta/models/{model}:generateContent`; an OpenAI-compatible
`/v1/chat/completions` alone is not enough. The base URL is checked at
startup: it must be the service root, without `/v1`, `/v1beta` or `/openai`.

## Through the Antigravity CLI

If you use Google Antigravity, basira can reach the model through its
command-line program `agy` instead of the API. No API key is needed: the
CLI works with the account you signed in with (`agy login`), under that
account's plan and terms.

```bash
basira ocr mybook.pdf --source-language chechen --backend agy
```

To use it for every command in a folder, set `BASIRA_BACKEND=agy` in the
environment or in `.env`; `--backend gemini` then goes back to the API for
one command.

For every page basira puts the page image (and its strips) into an empty
temporary folder and runs `agy` there once, in its headless mode, with the
same prompt. The reply becomes the page. Everything else works as before:
`--resume`, `--strips`, `--sentence-markers`, `capture`, `translate`, the
log file. A book started through the API can be continued with
`--resume --backend agy`, and the other way round.

What is different:

- Model names are the CLI's own (`agy models`); `--thinking-level` is
  passed to it as `--effort`.
- `--media-resolution` cannot be used: the CLI opens the image itself.
- A page took about a minute in our runs, roughly twice as long as through
  the API.
- Every page counts against your Antigravity quota (`agy usage`).
- Every page is one conversation of the CLI. basira removes it from the
  CLI's history again once the page is read, so a book does not leave
  hundreds of entries there; your other conversations are not touched.

On our test pages the accuracy was in the same range as through the API:
see [docs/benchmark.md](docs/benchmark.md). The backend was tested on macOS.

## Usage

Every command documents its options: `basira <command> --help`. All of
them also take `--log-format auto|live|plain|json` (what the terminal
shows), `-v`/`--verbose` and `--no-log` (see [The log file](#the-log-file)).

### `basira ocr PDF_FILE`

| Option | Purpose |
|--------|---------|
| `--source-language` | OCR prompt: `english` (default), `arabic`, `chechen`, `french`, `german`, `russian`, or your own |
| `--page-range` | `5` or `1-10`; pages keep their real numbers |
| `--dpi` | render resolution, 72–600 (default 300; a higher value gives the model no more detail, use `--strips` instead) |
| `--strips` | also send N overlapping full-resolution horizontal strips of each page in the same request, 0–8 (default 0; 3 recommended) |
| `--thinking-level` | reasoning effort: `low`, `medium`, `high` or `xhigh` (default: not sent, the model decides; leave it unset) |
| `--media-resolution` | token budget per image: `low`, `medium`, `high` or `ultra_high` (default: the model's; leave it unset) |
| `--sentence-markers` | ask the model for a marker after every sentence and remove the markers from the text: for pages the model stops with RECITATION; not recorded in the file, type it on every run that needs it |
| `--model`, `-m` | model name, overrides `GEMINI_MODEL` |
| `--backend` | how the model is reached: `gemini` (default: the API or a gateway) or `agy` (see [Through the Antigravity CLI](#through-the-antigravity-cli)); overrides `BASIRA_BACKEND` |
| `--custom-prompt` | prompt text, or a path to a prompt file |
| `--prompts-dir` | your own prompt directory (see [docs/prompts.md](docs/prompts.md)) |
| `--output-dir` | workspace directory (default `./workspace`) |
| `--image-format` | format of the rendered page images: `PNG` (default), `JPEG` or `TIFF` |
| `--no-images` | do not keep the rendered page images |
| `--resume` / `--overwrite` | continue with the file's settings (keeps finished pages, retries failed ones) / replace the output: all of it, or only the pages of `--page-range` (typed options then apply to those pages only) |

#### Getting the most accurate text

```bash
basira ocr book.pdf --source-language chechen --strips 3
```

Three things matter, in this order:

1. **The model.** A stronger vision model makes the biggest difference,
   more than any option. The default is `gemini-4-hydrogen`; choose
   another with `--model` or `GEMINI_MODEL`.
2. **`--strips 3`.** The model spends a fixed token budget on every image,
   whatever its size: a page at 600 dpi gets no more detail than at 300.
   Strips add budget: the model sees the whole page for layout plus each
   third of it at full resolution, so small letters and signs are read
   better. More than 3 strips did not help in our tests.
3. **Leave `--thinking-level` unset.** The model's default level was the
   most accurate for OCR. `low` made more than twice as many wrong words
   and sometimes wrote a whole page with lookalike Unicode characters;
   `xhigh` was not more accurate than the default.

`--media-resolution ultra_high` and a higher `--dpi` did not make the text
more accurate in our tests, so leave them at their defaults. Requests with
strips or `ultra_high` use a 300 s timeout instead of 120 s; a gateway in
between has to allow that. The measurements are in [Accuracy](#accuracy).

`--thinking-level` and `--media-resolution` need a model that supports them
(Gemini 3 and later); a gateway has to pass them through.

### `basira capture NAME`

`NAME` is the name of the book: the output is `<workspace>/NAME/NAME.md`.

| Option | Purpose |
|--------|---------|
| `--source-language`, `--strips`, `--thinking-level`, `--media-resolution`, `--sentence-markers`, `--model`, `--backend`, `--custom-prompt`, `--prompts-dir`, `--output-dir` | the same as for `ocr` |
| `--host` | address to listen on (default `0.0.0.0`: every network interface of the computer) |
| `--port` | port to listen on (default 8765; `0` takes any free port) |

There is no `--resume` or `--overwrite`: an existing book is always
continued, and a page is replaced only when you retake it on the phone.

### `basira translate MARKDOWN_FILE`

| Option | Purpose |
|--------|---------|
| `--target-language` | `english` (default), `arabic`, `chechen`, `french`, `german`, `russian`, or your own |
| `--model`, `-m` | model name |
| `--backend` | `gemini` (default) or `agy`, as for `ocr` |
| `--custom-prompt` | prompt text or file with `{text}`, optionally `{context_section}` and `{source_language}` |
| `--prompts-dir` | your own prompt directory |
| `-o`, `--output` | output file (default `<name>_<language>.md` next to the input) |
| `--resume` / `--overwrite` | continue with the file's settings (keeps finished pages, retries failed ones) / delete the output and start over |

### `basira typst MARKDOWN_FILE`

All options are optional overrides of the frontmatter and template defaults.
The PDF is written next to the markdown unless `-o` is given. Pages that
failed in an earlier step are left out of the book, with a warning that
names them. A `translator_preface:` path in the frontmatter is relative to
the markdown file; `--translator-preface` is relative to where you run the
command. A ready example is [examples/translator_preface.md](examples/translator_preface.md).

| Option | Purpose |
|--------|---------|
| `--title`, `--author` | book metadata |
| `--subtitle`, `--version`, `--date` | title-page lines |
| `--translator-preface` | markdown file inserted after the title page ([example](examples/translator_preface.md)) |
| `--lang` | document language code (default: from the frontmatter) |
| `--header` | running header text (default: the title) |
| `--toc-title`, `--toc` / `--no-toc` | table of contents heading, and whether to include it |
| `--template` | your own copy of the template (see Customizing) |
| `-o`, `--output` | output PDF (default: next to the markdown) |

Page size, margins, fonts and spacing are set in the template, not on the
command line.

## Configuration

Environment variables, or a `.env` file in the current directory:

| Variable | Purpose |
|----------|---------|
| `GEMINI_API_KEY` | API key (required, except with the `agy` backend; `GOOGLE_API_KEY` also works) |
| `GEMINI_MODEL` | model name, default `gemini-4-hydrogen` |
| `GEMINI_BASE_URL` | Gemini-protocol gateway, see above |
| `BASIRA_BACKEND` | `gemini` (default) or `agy`, see [Through the Antigravity CLI](#through-the-antigravity-cli) |
| `BASIRA_OUTPUT_DIR` | workspace directory, default `./workspace` |
| `BASIRA_PROMPTS_DIR` | your own prompt directory |

The workspace holds one folder per book:

```
workspace/mybook/
├── mybook.md            OCR result, one <!-- Page N --> block per page
├── mybook_russian.md    translation
├── mybook_russian.pdf   typeset book
└── images/              rendered page images
```

## Customizing

Take a copy of the built-in template or prompts, edit it, and point basira
at it:

```bash
basira export template              # writes ./template.typ
basira typst book.md --template template.typ

basira export prompts               # writes ./prompts/ocr/*.txt and ./prompts/translate/*.txt
basira ocr book.pdf --prompts-dir prompts
```

- **Layout.** [`template.typ`](src/basira_vision/templates/template.typ) is a
  Typst file with Pandoc variables. It sets an A5 book (148×210 mm, 11pt,
  PT Serif); page size, margins, fonts, spacing, title
  page and running heads are all changed there. Keep `horizontalrule` and
  `divider` (scene breaks) in your copy: the converted text calls them.
- **Languages.** A prompt directory (`--prompts-dir` or `BASIRA_PROMPTS_DIR`)
  is searched before the built-in prompts, so it can change a language or
  add one (`ocr/<language>.txt`, `translate/<language>.txt`). See
  [docs/prompts.md](docs/prompts.md).

## Limitations

- **Gemini protocol or the Antigravity CLI only.** Other models work through
  a Gemini-compatible gateway (see above). There is no native client for
  OpenAI-compatible APIs.
- **The translation context is one page.** A name that first appears on
  page 5 and comes back on page 200 is not guaranteed to be translated the
  same way. There is no glossary yet.
- **Text only.** Illustrations are not carried over, and complex tables or
  multi-column layouts may need manual cleanup in the markdown.
- **Models make mistakes.** They can skip or invent a line, especially in
  footnotes and damaged areas, and they tend to "correct" rare words, old
  spellings and printing errors to a more common form. Reviewing the
  markdown between steps is part of the workflow, not an optional extra.
- **The model can leave its reasoning in the text.** Rarely, it starts
  thinking aloud in the middle of a page ("Wait…", "Let me…") instead of
  keeping that out of its answer, and then writes a paragraph again. No
  option prevents it; reviewing the markdown catches it.

## Rights and privacy

Use Basira Vision on public-domain works, or on works you have the right to
translate and publish.

Page images and text are sent to the model endpoint you configure (Google's
API by default). Do not process confidential documents with a service you do
not trust. The tool has no telemetry; the API key is only used to call that
endpoint. The log file a run keeps stays on your disk, next to the book, and
holds neither the text of the pages nor the key.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md): modules, page files, resume and the sliding window
- [docs/prompts.md](docs/prompts.md): prompt templates and adding languages
- [docs/benchmark.md](docs/benchmark.md): how the accuracy numbers were measured
- [CHANGELOG.md](CHANGELOG.md)
