<img src="docs/icon.png" width="96" align="right" alt="VST icon">

# VST – Video Speech Translator

**Watch English videos in Turkish, German, Spanish and 21 other languages.** VST is an app
for Mac and Windows that listens to an English video, translates it and speaks the translation.
Everything is processed on your own computer: no subscription, no cloud.

[Türkçe](README.tr.md)

| Windows | Mac |
|---|---|
| ![VST on Windows while it is working on a video](docs/screenshot-windows.jpg) | ![VST on a Mac while it is working on a video](docs/screenshot.jpg) |

## What it does

- Takes a YouTube link or a video file from your computer
- Recognizes the speech, translates it and creates a new voice
- Lets you check and correct the translation before the voice is made
- Tells up to 6 speakers apart and gives each one a voice similar to their own
- Can also use a standard voice or your own sample
- Can slow down the picture where the translated sentence needs more time
- Saves the video with both sound tracks and translated subtitles
- Keeps several languages per video, so you can switch between them
- Shows progress, remaining time and what each CPU core is doing
- Interface in Turkish, English and German

## Languages

The video has to be in English. VST translates into Arabic, Chinese, Danish, Dutch, Finnish, French,
German, Greek, Hindi, Italian, Japanese, Korean, Malay, Norwegian, Polish, Portuguese, Russian,
Spanish, Swahili, Swedish and Turkish. All languages use the same models, so there is nothing extra to
download.

Choose the language under **Translate into** before you add a video. To get the same video in one more
language, open it and use **Another language**.

Turkish is the best tested language. The others were only checked with one short text each: a speech
recognizer understood the generated voice in all of them. Please review the translation before you share a
video.

## What you need

| | Mac | Windows |
|---|---|---|
| Computer | Apple silicon (M1 or newer) | 64-bit Intel or AMD, NVIDIA graphics card with 8 GB or more |
| System | macOS 14 or newer | Windows 10 (version 2004) or newer |
| Memory | 16 GB | 16 GB |
| Free space | 25 GB | 35 GB (45 GB with the large translation model) |
| Also needed | Apple's command line tools: `xcode-select --install` | a current NVIDIA driver |

So far VST has only been tested on two computers: a MacBook Pro with M5 and 16 GB, where a 3-minute clip
took about 4.5 minutes, and a Windows 11 PC with an RTX 5070 Ti and an RTX 5070.

## Install on a Mac

Download this repository, open Terminal in its folder and run:

```bash
bash install.sh
```

This downloads about 16 GB, mostly AI models. If it stops, run it again: finished parts are skipped.
Afterwards **VST** is in the `Applications` folder of your home folder. The program and your videos are
in `~/video-tr`. Please don't move that folder.

To check that everything works:

```bash
~/video-tr/env-app/bin/python ~/video-tr/app/selbsttest.py
```

**Uninstall:** delete `~/video-tr` and `~/Applications/VST.app`. Your finished videos are in
`~/video-tr/projekte`, so save them first.

## Install on Windows

1. Click **Code → Download ZIP** at the top of this page and unpack the file.
2. Double-click `install.cmd` in the unpacked folder. If Windows warns about an unknown publisher, that is
   because the file is not signed.

This downloads about 20 GB, mostly AI models, or about 30 GB on PCs with 24 GB or more graphics memory,
which get a larger translation model. If it stops, run it again: finished parts are skipped. Afterwards
**VST** is on the desktop and in the Start menu. The program and your videos are in the folder `video-tr`
in your user folder. Please don't move that folder.

To check that everything works, run this in PowerShell:

```powershell
& "$HOME\video-tr\env-app\Scripts\python.exe" "$HOME\video-tr\app\selbsttest.py"
```

**Uninstall:** delete the folder `video-tr` and the two **VST** shortcuts. Your finished videos are in
`video-tr\projekte`, so save them first.

## Please use it fairly

- Only use videos you have the right to use. YouTube's terms usually don't allow downloads.
- VST can imitate voices. Only do that with the speaker's permission, and tell people when a voice was
  made by AI.
- Translations can contain mistakes. Don't rely on them for medical, legal or other important matters.

## How it works

| Step | Tool | File |
|---|---|---|
| Speech recognition | Whisper large-v3 (Mac: MLX, Windows: WhisperX) | `app/asr.py` |
| Translation | TranslateGemma 12B, on Windows also 27B (Ollama) | `app/translate.py` |
| New voice | Chatterbox Multilingual | `app/tts.py`, `app/voice.py` |
| Telling speakers apart | CAMPPlus (part of Chatterbox) | `app/sprecher.py` |
| Languages | | `app/sprachen.py` |
| Picture and sound | FFmpeg | `app/strecken.py`, `app/mix.py` |
| Server and interface | FastAPI, one HTML page | `app/server.py`, `app/index.html` |
| Mac window | Swift, WebKit | `mac/VST.swift` |
| Windows window | Python, WebView2 | `windows/start.pyw` |

Both systems share the code in `app/`. The server only listens on your own computer (`127.0.0.1`). Comments in the code are in German.

The detailed manual is [MANUAL.txt](MANUAL.txt).

## License

VST's own code: [MIT](LICENSE). The models and tools have their own licenses, see
[THIRD_PARTY.md](THIRD_PARTY.md).
