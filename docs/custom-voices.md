# Custom voices

The chat speech can use your own voices. You can add any Piper voice, a game character, or a voice that you trained.
Use the catalog for the voices that the program lists.

## Add a voice

1. Open **Voice → Neural voices → Add your own voice…**. You can also drop a file onto the Voice catalog window.
2. Select the file.
3. Wait for the check. The program speaks one test phrase.
4. Look at the voice list. The new voice has an "own" label, and the program selects it.

## What you can add

| What | Notes |
|---|---|
| A Piper model: `name.onnx` with `name.onnx.json` in the same folder | Select the `.onnx` file. The program finds the `.onnx.json` file next to it. This is the format of [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) and of most community models. |
| An archive (`.zip`, `.tar.gz`, `.tar.bz2`) or a folder with these files | The program takes only the model, its json, `tokens.txt`, `voice.json`, and the license notes. It ignores all other files. |
| A `.pgvoice` file | This is the package that this program exports (see below). |
| A ready sherpa-onnx voice folder (`model.onnx`, `tokens.txt`) | The program uses it as it is. |

The program converts a raw Piper model when you add it.
It makes `tokens.txt` from the phoneme table.
It adds the model information that the speech engine needs to the end of the `.onnx` file.
The original file does not change.
The program copies the converted voice to `data/voices`. A medium voice takes about 60 MB.

Use only models that have **eSpeak phonemes** (`"phoneme_type": "espeak"`). This is the default of Piper.
The program does not support models of other engines. These are XTTS, RVC, Silero, Coqui TTS checkpoints, and `.pth` or `.ckpt` files.

The program refuses a file in these cases:

* The model file is larger than 400 MB.
* The archive has more than 400 files.
* The archive has links or paths that leave the archive.

## Where to find voices

* [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) has every official Piper voice. It has more voices than the catalog.
  Download the `.onnx` file and the `.onnx.json` file of a voice into one folder. Then add the `.onnx` file.
* Search on Hugging Face for `piper` and the language or the character. Download the file `*.onnx` and its `*.onnx.json`.
* Do not use voice conversion models (RVC, `.pth` and `.index`). They convert recorded speech. They cannot read text.

## Make your own voice

You can train a Piper voice, or you can fine-tune an existing voice, with your recordings.
Follow the [official guide](https://github.com/rhasspy/piper/blob/master/TRAINING.md) or use a graphical tool such as
[TextyMcSpeechy](https://github.com/domesticatedviking/TextyMcSpeechy).

You need these items:

* A few hundred clean recordings, with the text of each recording.
* A video card.
* Several hours of training time.

After training, export the result to ONNX (`python3 -m piper_train.export_onnx`).
Keep the `.onnx.json` file that the training made. Add both files as described above.

## Licenses and rights

The program cannot know the license of a voice that you add. It shows the license as unknown.

The voice of a real person, an actor, or a game character is protected by law.
The recordings and the voice belong to someone else. A model made from them is not licensed to you.
You decide if you use such a voice on a stream or in a video. You take the risk. The rules of the platform also apply.
Do not publish voices that you do not have the right to share.

## Share a voice: the .pgvoice package

1. Open the Voice catalog.
2. Select the "Installed only" filter.
3. Click **Export** at the custom voice.

The exported file is a normal zip file with these files:

| File | Content |
|---|---|
| `voice.json` | `{"format": 1, "name", "language", "license", "author", "description"}`. Each text field has at most 200 characters. |
| `model.onnx` | The voice model, ready for the speech engine. |
| `tokens.txt` | The phoneme table. |
| `MODEL_CARD` | Optional notes. The program shows a line `* License: ...`. |

Write the license and the author of the voice into `voice.json` before you share the file.
The program shows them to the person who adds the file.

## If the program refuses a file

| Message | Reason |
|---|---|
| The voice is not recognized | The folder has no `.onnx` file. Or a raw Piper model has no `.onnx.json` file next to it. Or the json file is broken. |
| The archive is unsafe or too large | The archive has paths that leave the archive, links, too many files, or a file over the limit. |
| This model does not use eSpeak phonemes | The `phoneme_type` value is not `espeak`. |
| The model does not run | The file is damaged, or the model is not a Piper/VITS export. |
