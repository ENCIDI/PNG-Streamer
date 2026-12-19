# Custom voices

Besides the voices in the catalog, the chat speech can use voices you bring yourself: any Piper voice, a game character or a voice you trained.
Open **Speech → Neural voices → Add your own voice…** (or drop a file onto the Voice catalog window).
The voice is checked, test-spoken once, shown in the list with an "own" label and selected.

## What you can add

| What | Notes |
|---|---|
| A Piper model: `name.onnx` with `name.onnx.json` next to it | Pick the `.onnx`; the `.onnx.json` is found beside it. This is the format of [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) and of most community models. |
| An archive (`.zip`, `.tar.gz`, `.tar.bz2`) or a folder with those files | Only the model, its json, `tokens.txt`, `voice.json` and license notes are taken; everything else is ignored. |
| A `.pgvoice` file | The package this program exports (see below). |
| A ready sherpa-onnx voice folder (`model.onnx`, `tokens.txt`) | Used as it is. |

A raw Piper model is converted on import: the phoneme table becomes `tokens.txt` and the model information the speech engine needs
is appended to the `.onnx` file. The original file is not touched. About 60 MB of a medium voice are copied into `data/voices`.

Only models that use **eSpeak phonemes** (`"phoneme_type": "espeak"`, the default of Piper) are supported.
Models of other engines (XTTS, RVC, Silero, Coqui TTS checkpoints, `.pth` or `.ckpt` files) are not.

Limits: the model file up to 400 MB, at most 400 files in an archive, links and paths leaving the archive are refused.

## Where to find voices

* [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) holds every official Piper voice (more than the catalog lists).
  Download the `.onnx` and the `.onnx.json` of a voice into one folder and add the `.onnx`.
* Hugging Face search: `piper` plus the language or character. Take the file named `*.onnx` and its `*.onnx.json`.
  Models for voice conversion (RVC, `.pth` + `.index`) cannot be used here: they convert recorded speech and do not read text.

## Making your own voice

Piper voices can be trained or fine-tuned from recordings; follow the
[official guide](https://github.com/rhasspy/piper/blob/master/TRAINING.md) or a graphical tool such as
[TextyMcSpeechy](https://github.com/domesticatedviking/TextyMcSpeechy). You need a few hundred clean recordings with their text,
a video card and several hours. Export the result to ONNX (`python3 -m piper_train.export_onnx`), keep the `.onnx.json`
that training produced and add them as described above.

## Licenses and rights

The program cannot know the license of a voice you add and marks it as unknown. The voice of a real person, an actor or a game
character is protected: the recordings and the voice belong to someone else, and models made from them are not licensed to you.
Using such a voice on a stream or in a video is your own decision and your own risk, and the rules of the platform apply as well.
Do not publish voices that you do not have the right to share.

## Sharing: the .pgvoice package

A custom voice can be saved with **Export** in the Voice catalog (the "Installed only" filter shows it). The file is a normal zip:

| File | Content |
|---|---|
| `voice.json` | `{"format": 1, "name", "language", "license", "author", "description"}`, text fields up to 200 characters |
| `model.onnx` | the voice model, ready for the speech engine |
| `tokens.txt` | the phoneme table |
| `MODEL_CARD` | optional notes, a line `* License: ...` is shown in the program |

Put the license of the voice and the author into `voice.json` before sharing: they are shown to whoever adds the file.

## If a file is refused

| Message | Reason |
|---|---|
| Could not recognize the voice | no `.onnx`, or no `.onnx.json` next to a raw Piper model, or the json is broken |
| The archive is unsafe or too large | paths leaving the archive, links, too many files or a file over the limit |
| This model does not use eSpeak phonemes | `phoneme_type` is not `espeak` |
| The model does not run | damaged file, or a model that is not a Piper/VITS export |
